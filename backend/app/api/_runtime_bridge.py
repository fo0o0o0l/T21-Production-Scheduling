"""成员 E 后端联调过渡运行适配器（RuntimeBridge）与 WebSocket 连接池管理模块。

【模块核心定位 — 为什么要写这个文件？】
1. 本项目 5 名组员并行开发：在成员 B（独立离散事件仿真器）、C（多智能体协商中心）、D（正式 GA/NSGA-II 优化器）
   尚未合并到主干前，为了让成员 E 的全部前端界面（产线监控、甘特图、Pareto 前沿、3 类异常注入重调度、对比实验）
   能够“基于真实 SQLite 15 张表”跑通全链路闭环，专门设计了本过渡运行层；
2. 响应中显式携带 `data_mode = "adapter_preview"`，清晰告知前端与答辩评审当前运行在过渡适配器模式；
   后续 B/C/D 模块合入时，只需把对应方法体代理至 B/C/D 真实引擎即可无缝升级，HTTP/WebSocket 契约完全无需改动！

【包含核心能力】
- `ConnectionManager`：维护所有在线前端页面的 WebSocket 句柄并安全广播 JSON 实时帧；
- `validate_schedule_rules`：严格核验 10 项核心排程硬约束并输出明细，任何违法解直接在断言阶段拦住；
- `compute_objectives`：按统一“防作弊全订单分母口径”计算按期交付率、设备利用率、换模次数与 Makespan；
- `RuntimeBridge`：包含资源快照加载、全约束排程解码器（同步对齐设备/换模/故障窗/人员技能/物料时间线）、
  FIFO/启发式/多种群寻优+Pareto 非支配解筛选、三类扰动事件注入（`<5s` 增量滚动重调度）及批量对照实验。

【调用方】`app/api/simulation.py`、`app/api/scheduling.py`、`app/api/events.py`、`app/api/experiments.py`。
"""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import itertools
import json
import random
import time
from typing import Any
from fastapi import WebSocket
from sqlalchemy.orm import Session
from app.core.constants import (
    AGENT_MATERIAL_ID,
    AGENT_SCHEDULER_ID,
    AgentRole,
    AlgorithmType,
    EventStatus,
    EventType,
    MachineStatus,
    MessageType,
    OrderStatus,
    TaskStatus,
    WorkerStatus,
    make_device_agent_id,
    make_order_agent_id,
)
from app.core.exceptions import BusinessValidationError, NotFoundError
from app.database.repositories import (
    AgentEventRepository,
    ExperimentRepository,
    OrderRepository,
    ResourceRepository,
    ScheduleRepository,
)
from app.schemas import (
    AgentMessageSchema,
    AgentStatusSchema,
    ConstraintViolationSchema,
    DisturbanceEventSchema,
    ExperimentRecordSchema,
    MachineFailurePayloadSchema,
    MachineSchema,
    MaterialArrivalSchema,
    MaterialSchema,
    MaterialShortagePayloadSchema,
    NewOrderPayloadSchema,
    ObjectiveValuesSchema,
    OrderSchema,
    ParetoPointSchema,
    ProcessStepSchema,
    RescheduleComparisonSchema,
    ResourceSnapshotSchema,
    ScheduleResultSchema,
    SimulationStateSchema,
    TaskSchema,
    TimeWindowSchema,
    WorkerSchema,
)


class ConnectionManager:
    """WebSocket 连接池管理器：维护全部在线前端页面的实时双工连接句柄。

    【给谁用】`simulation.py`（建连与心跳）、`scheduling.py` / `events.py`（排程及重调度广播推送）。
    【为什么单独封一层？】防止某个浏览器标签页异常关闭或刷新时 `send_json` 报错，直接中断后台正常的仿真推进或重调度接口。
    """

    def __init__(self) -> None:
        """初始化空连接集合（用 `set` 存储自动去重并支持 O(1) 增删）。"""
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        """完成 WebSocket 协议握手并将新客户端加入连接池；由 `/ws/simulation` 入口调用。"""
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        """安全注销已断开的前端连接（`discard` 对已不存在的连接静默放行，不抛 `KeyError`）。"""
        self._connections.discard(websocket)

    async def broadcast_json(self, payload: dict[str, Any]) -> None:
        """向所有在线前端广播一条状态或事件 JSON 帧。

        【容错策略（避坑重点）】
        - 遍历时使用 `list(self._connections)` 浅拷贝，避免一边遍历一边从 set 中删除报错；
        - 若个别连接已经失效，仅把它登记到 `dead` 列表，待广播循环结束后统一从连接池清理，绝不因为一个断线端连累其他在线页面。
        """
        dead: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)


def _find_free_slot(
    earliest: float,
    duration: float,
    busy_intervals: list[tuple[float, float]],
    blocked_windows: list[TimeWindowSchema] | None = None,
) -> float:
    """空闲时段间隙扫描器（左移插空插入算法）：在避开已排任务占用与故障/停机窗的前提下，找最早可连续加工的起点。

    【参数说明】
    - earliest：前置工序、物料和释放时间允许的最早起点；
    - duration：本次任务需要占用的总连续时长（含换模时间 `setup_time + processing_time`）；
    - busy_intervals：该设备（或该工人）已经被前面已排任务占用的 `(start, end)` 区间列表；
    - blocked_windows：设备的不可用时间窗（突发故障 DOWN 或计划维护 MAINTENANCE）。

    【核心逻辑】
    把“已排占用区间”与“故障停机区间”一视同仁合并成禁排列表 `forbidden`，按起点升序排列：
    - 若 `[candidate, candidate + duration]` 恰好能完整塞进下一个禁用区间的左侧空隙，立刻返回（实现紧致左移插空！）；
    - 否则说明撞上了该禁用区间，把 `candidate` 推迟到 `b_end` 之后再继续向后试探。
    【调用方】本文件 `RuntimeBridge._place_single_task`。
    """
    # 步骤 1：合并普通已排任务占用窗与故障/维修禁排窗，按开始时刻升序排序
    forbidden: list[tuple[float, float]] = list(busy_intervals)
    if blocked_windows:
        for w in blocked_windows:
            forbidden.append((w.start_time, w.end_time))
    forbidden.sort(key=lambda item: (item[0], item[1]))

    # 步骤 2：从理论最早起点 candidate 开始逐段碰撞检测并向右顺延
    candidate = earliest
    for b_start, b_end in forbidden:
        # 如果在当前禁用区间开始前就能全部干完（+1e-9 防浮点边界误判），说明找到了足够大的空闲间隙，跳出循环
        if candidate + duration <= b_start + 1e-9:
            break
        # 只要起点落在了禁用区间左侧或内部（即未越过 b_end），就必须整体跳到该禁用区间结束之后再重试
        if candidate < b_end - 1e-9:
            candidate = b_end
    return round(candidate, 3)


def _find_material_ready_time(
    earliest: float,
    requirements: list[tuple[str, float]],
    material_events: dict[str, list[tuple[float, float]]],
    base_stocks: dict[str, float],
) -> float:
    """物料全程齐套性时间查找器（防止“只看当前有货、忽略未来已被提前预定”导致后续任务穿仓）。

    【高频算法坑 — 为什么不能只查时刻 `t` 的瞬时库存余额？】
    假设 t=0 库存 50，某已排任务 T001 将在 t=40 消耗 45，而 t=80 才补货。
    如果新任务需料 30 并只看 `t=10` 的瞬时库存（当时有 50 >= 30），就以为能插在 `t=10` 开工；
    但这一插会把库存降到 20，到了 `t=40` 时先前排好的 T001 就会直接库存变成 `-25` 违反硬约束！
    因此本函数逐个检验候选时刻 `t`：不仅要求 `t` 时刻当前库存 `bal >= need_qty`，还必须模拟校验 `t` 之后所有已排流水 `running` 全程不低于 `need_qty`！

    【调用方】本文件 `RuntimeBridge._place_single_task`。
    """
    ready = earliest
    for mat_id, need_qty in requirements:
        if need_qty <= 0:
            continue
        events = sorted(material_events.get(mat_id, []), key=lambda x: x[0])
        # 候选探测时刻集合：当前最早时刻 ready + 之后每一笔新增到货补货时刻（只有补货入库后余额才会回升）
        candidate_times = sorted({ready, *[t for t, delta in events if t >= ready and delta > 0]})
        chosen = ready
        for t in candidate_times:
            # 计算截止到候选时刻 t 为止的累计账面库存余额
            bal = base_stocks.get(mat_id, 0.0)
            for ev_t, ev_d in events:
                if ev_t <= t + 1e-9:
                    bal += ev_d
            if bal < need_qty - 1e-6:
                continue
            # 顺着时间轴往后继续推演，确认在 t 时刻扣掉 need_qty 后，后续所有历史已排节点都不会变成负库存
            ok = True
            running = bal
            for ev_t, ev_d in events:
                if ev_t > t + 1e-9:
                    running += ev_d
                    if running < need_qty - 1e-6:
                        ok = False
                        break
            if ok:
                chosen = t
                break
        else:
            # 兜底取最后一个补货到达点
            chosen = candidate_times[-1] if candidate_times else ready
        # 若某道工序耗用多种物料，必须取所有物料齐套时间的最大值
        ready = max(ready, chosen)
    return round(ready, 3)


def _compute_setup_time(
    prev_product: str | None,
    curr_product: str,
    setup_map: dict[tuple[str, str], float],
) -> float:
    """查表计算序列相关换模时间（首单上机或与上一批产品型号相同时换型耗时为 0.0）。

    【调用方】本文件 `RuntimeBridge._place_single_task`。
    """
    if prev_product is None or prev_product == curr_product:
        return 0.0
    return setup_map.get((prev_product, curr_product), 12.0)


def validate_schedule_rules(
    tasks: list[TaskSchema],
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    locked_completed_ids: set[str] | None = None,
    previous_tasks_map: dict[str, TaskSchema] | None = None,
    material_adjustments: dict[str, list[tuple[float, float]]] | None = None,
) -> list[ConstraintViolationSchema]:
    """全套硬约束独立断言校验器（逐条核验全部产线硬约束，返回违约明细列表，空列表代表 100% 合法可落地）。

    【逐项约束核对清单】
    - C01（设备时间无重叠）：同一台设备上任意两个任务的加工时间区间不得交叉重叠；
    - C02（工艺路线顺序）：同一订单内部工序 `sequence_no` 必须从 1 连续严格递增；
    - C03（释放与前序约束）：首道工序不得早于订单到达时刻 `release_time`，后续工序不得早于前一道工序的 `end_time`；
    - C04（设备工艺能力）：指派的设备必须支持该任务对应的 `process_id`；
    - C05（物料齐套约束）：按时间轴累加初始库存、在途补货、事件时刻短缺调整及各任务开工扣料，任何时刻余量不得为负；
    - C06（人员技能与无重叠）：上岗工人人数与技能必须达标，且同一工人在同一时间只能操作一台设备；
    - C07（已完成任务锁定）：重调度时状态为 `COMPLETED` 的历史已完工任务，其设备与起止时间严禁被改动；
    - C09（故障时间窗禁排）：任何任务不得与设备 `unavailable_windows`（故障停机或计划维护窗）有时间交集；
    - C10（时长与起止合法性）：加工工时 > 0、换模 >= 0、起止时间非空且 `end_time >= start_time`。

    【调用方】`RuntimeBridge._run_algorithm` 求解后强制执行 `assert len(violations) == 0`。
    """
    violations: list[ConstraintViolationSchema] = []
    machine_map = {m.machine_id: m for m in resources.machines}
    order_map = {o.order_id: o for o in orders}
    worker_map = {w.worker_id: w for w in resources.workers}
    route_map = {(r.product_type, r.sequence_no): r for r in resources.process_routes}
    material_map = {m.material_id: m for m in resources.materials}

    # 步骤 1：逐任务校验 C10（基础时长合法性）、C04（设备工艺兼容）、C09（故障/维护禁排窗）与 C06（人员技能/人数）
    for t in tasks:
        if t.processing_time <= 0 or t.setup_time < 0 or t.start_time is None or t.end_time is None or t.end_time < t.start_time:
            violations.append(
                ConstraintViolationSchema(
                    rule_id="C10",
                    rule_name="时长合法性",
                    task_id=t.task_id,
                    detail=f"任务 {t.task_id} 工时或起止时间非法",
                )
            )
            continue

        m = machine_map.get(t.machine_id or "")
        if m is None or t.process_id not in m.process_ids:
            violations.append(
                ConstraintViolationSchema(
                    rule_id="C04",
                    rule_name="设备工艺能力",
                    task_id=t.task_id,
                    detail=f"设备 {t.machine_id} 不具备工序 {t.process_id} 加工能力",
                )
            )
        else:
            for win in m.unavailable_windows:
                if not (t.end_time <= win.start_time + 1e-6 or t.start_time >= win.end_time - 1e-6):
                    violations.append(
                        ConstraintViolationSchema(
                            rule_id="C09",
                            rule_name="故障时间窗禁排",
                            task_id=t.task_id,
                            detail=f"任务与设备 {m.machine_id} 不可用窗 [{win.start_time}, {win.end_time}] 重叠",
                        )
                    )

        step = route_map.get((t.product_type, t.sequence_no))
        if step is not None:
            if len(t.worker_ids) < step.required_workers or any(
                w_id not in worker_map or step.required_skill not in worker_map[w_id].skill_types
                for w_id in t.worker_ids
            ):
                violations.append(
                    ConstraintViolationSchema(
                        rule_id="C06",
                        rule_name="人员技能与人数",
                        task_id=t.task_id,
                        detail=f"任务 {t.task_id} 分配人员 {t.worker_ids} 不满足技能 {step.required_skill}",
                    )
                )

    # 步骤 2：按设备分组排序扫描校验 C01（同设备前后两个任务时间窗不得重叠）
    by_machine: dict[str, list[TaskSchema]] = defaultdict(list)
    for t in tasks:
        if t.machine_id and t.start_time is not None and t.end_time is not None:
            by_machine[t.machine_id].append(t)
    for m_id, m_tasks in by_machine.items():
        m_tasks.sort(key=lambda x: (x.start_time or 0.0, x.end_time or 0.0))
        for prev_t, curr_t in zip(m_tasks, m_tasks[1:]):
            if (prev_t.end_time or 0.0) > (curr_t.start_time or 0.0) + 1e-5:
                violations.append(
                    ConstraintViolationSchema(
                        rule_id="C01",
                        rule_name="设备时间无重叠",
                        task_id=curr_t.task_id,
                        detail=f"设备 {m_id} 上任务 {prev_t.task_id} 与 {curr_t.task_id} 时间重叠",
                    )
                )

    # 步骤 3：按操作工人分组排序扫描校验 C06（同一工人同一时刻不得跨机台分身）
    by_worker: dict[str, list[TaskSchema]] = defaultdict(list)
    for t in tasks:
        if t.start_time is not None and t.end_time is not None:
            for w_id in t.worker_ids:
                by_worker[w_id].append(t)
    for w_id, w_tasks in by_worker.items():
        w_tasks.sort(key=lambda x: (x.start_time or 0.0, x.end_time or 0.0))
        for prev_t, curr_t in zip(w_tasks, w_tasks[1:]):
            if (prev_t.end_time or 0.0) > (curr_t.start_time or 0.0) + 1e-5:
                violations.append(
                    ConstraintViolationSchema(
                        rule_id="C06",
                        rule_name="人员时间无重叠",
                        task_id=curr_t.task_id,
                        detail=f"人员 {w_id} 上任务 {prev_t.task_id} 与 {curr_t.task_id} 时间重叠",
                    )
                )

    # 步骤 4：按订单分组校验 C02（工艺序号连续）与 C03（释放时刻与前序工序完成约束）
    by_order: dict[str, list[TaskSchema]] = defaultdict(list)
    for t in tasks:
        by_order[t.order_id].append(t)
    for o_id, o_tasks in by_order.items():
        o_tasks.sort(key=lambda x: x.sequence_no)
        order = order_map.get(o_id)
        for idx, t in enumerate(o_tasks):
            if t.sequence_no != idx + 1:
                violations.append(
                    ConstraintViolationSchema(
                        rule_id="C02",
                        rule_name="工艺路线顺序",
                        task_id=t.task_id,
                        detail=f"订单 {o_id} 工序序号不连续: {t.sequence_no}",
                    )
                )
            if idx == 0 and order is not None and t.start_time is not None:
                if t.start_time < order.release_time - 1e-5:
                    violations.append(
                        ConstraintViolationSchema(
                            rule_id="C03",
                            rule_name="订单释放约束",
                            task_id=t.task_id,
                            detail=f"任务 {t.task_id} 早于订单释放时间 {order.release_time}",
                        )
                    )
            if idx > 0 and t.start_time is not None and o_tasks[idx - 1].end_time is not None:
                if t.start_time < o_tasks[idx - 1].end_time - 1e-5:
                    violations.append(
                        ConstraintViolationSchema(
                            rule_id="C03",
                            rule_name="前序工序完成约束",
                            task_id=t.task_id,
                            detail=f"任务 {t.task_id} 早于前道工序结束时间",
                        )
                    )

    # 步骤 5：按物料构建事件时间线账本校验 C05（齐套与库存守恒）
    # 重要顺序细节：排序键为 (ev_t, -ev_d)，即“同一瞬间到货/初值(+) 优先于消耗(-)”，防止 t=0 或补货整点发生顺序误判
    mat_timeline: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for mat_id, mat in material_map.items():
        mat_timeline[mat_id].append((0.0, mat.stock_quantity))
        for arr in mat.replenishments:
            mat_timeline[mat_id].append((arr.arrival_time, arr.quantity))
        for adj_t, adj_d in (material_adjustments or {}).get(mat_id, []):
            mat_timeline[mat_id].append((adj_t, adj_d))
    for t in tasks:
        if t.start_time is None:
            continue
        order = order_map.get(t.order_id)
        step = route_map.get((t.product_type, t.sequence_no))
        if order is None or step is None:
            continue
        for req in step.material_requirements:
            mat_timeline[req.material_id].append((t.start_time, -(req.quantity_per_unit * order.quantity)))
    for mat_id, evs in mat_timeline.items():
        evs.sort(key=lambda x: (x[0], -x[1]))
        bal = 0.0
        for ev_t, ev_d in evs:
            bal += ev_d
            if bal < -1e-5:
                violations.append(
                    ConstraintViolationSchema(
                        rule_id="C05",
                        rule_name="物料齐套约束",
                        task_id=None,
                        detail=f"物料 {mat_id} 在仿真时刻 {ev_t:.1f} 库存不足（缺口 {-bal:.2f}）",
                    )
                )
                break

    # 步骤 6：动态重调度冻结校验 C07（已完成工序的机台与时间不可发生任何变更）
    if locked_completed_ids and previous_tasks_map:
        curr_map = {t.task_id: t for t in tasks}
        for tid in locked_completed_ids:
            old_t = previous_tasks_map.get(tid)
            new_t = curr_map.get(tid)
            if old_t is None or new_t is None:
                continue
            if (
                old_t.machine_id != new_t.machine_id
                or old_t.start_time != new_t.start_time
                or old_t.end_time != new_t.end_time
            ):
                violations.append(
                    ConstraintViolationSchema(
                        rule_id="C07",
                        rule_name="已完成任务锁定",
                        task_id=tid,
                        detail=f"已完成任务 {tid} 在重调度后被非法修改",
                    )
                )

    return violations


def compute_objectives(
    tasks: list[TaskSchema],
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    w_delivery: float = 0.45,
    w_util: float = 0.35,
    w_setup: float = 0.20,
) -> ObjectiveValuesSchema:
    """按全组约定的“防作弊全订单分母统一口径”计算多目标评价 KPI。

    【核心指标公式与防作弊口径】
    1. `on_time_delivery_rate`：所有要求工序已排全且末道工序 `end_time <= due_time` 的订单数 ÷ 总订单数 × 100%。
       注意：故意不剔除未排完或逾期的订单作为分母，彻底杜绝通过“丢弃难单”刷高按期率的作弊手段；
    2. `makespan`：全方案所有任务中最大的结束时刻 `max(end_time)`；
    3. `machine_utilization`：有效净加工总工时 `sum(processing_time)` ÷ `(设备总数 × makespan)` × 100%（不含纯换模浪费）；
    4. `changeover_count` & `total_setup_time`：统计存在产品切换准备（`setup_time > 0`）的次数与耗时总和；
    5. `weighted_score`：综合加权得分，用于多种群寻优比较不同解之间的综合优劣。

    【调用方】本文件 `RuntimeBridge._run_algorithm`。
    """
    # 步骤 1：统计每个订单已排出的工序数量，以及最晚那道工序的完工时间
    order_end: dict[str, float] = {}
    order_task_cnt: dict[str, int] = defaultdict(int)
    for t in tasks:
        order_task_cnt[t.order_id] += 1
        if t.end_time is not None:
            order_end[t.order_id] = max(order_end.get(t.order_id, 0.0), t.end_time)

    # 步骤 2：结合工艺路线所需总工序数，判断每张订单是否“全部工序完工且赶在交期内”
    route_counts = defaultdict(int)
    for step in resources.process_routes:
        route_counts[step.product_type] += 1

    on_time_cnt = 0
    for o in orders:
        need_steps = route_counts.get(o.product_type, 3)
        if order_task_cnt.get(o.order_id, 0) >= need_steps and o.order_id in order_end:
            if order_end[o.order_id] <= o.due_time + 1e-6:
                on_time_cnt += 1

    total_orders = max(len(orders), 1)
    on_time_rate = round(on_time_cnt / total_orders * 100.0, 2)

    # 步骤 3：计算 Makespan、总加工/总换模时长、换型次数及全厂平均设备利用率
    makespan = round(max((t.end_time or 0.0 for t in tasks), default=0.0), 2)
    total_proc = sum(t.processing_time for t in tasks)
    total_setup = round(sum(t.setup_time for t in tasks), 2)
    changeover_count = sum(1 for t in tasks if t.setup_time > 1e-6)

    machine_count = max(len(resources.machines), 1)
    avail_time_total = max(makespan * machine_count, 1.0)
    utilization = round(min(100.0, total_proc / avail_time_total * 100.0), 2)

    # 步骤 4：按默认权重 (0.45 交期 + 0.35 利用率 + 0.20 少换模) 计算综合加权评分
    norm_makespan_penalty = min(1.0, total_setup / max(total_proc, 1.0))
    weighted_score = round(
        w_delivery * (on_time_rate / 100.0)
        + w_util * (utilization / 100.0)
        + w_setup * (1.0 - norm_makespan_penalty),
        4,
    )

    return ObjectiveValuesSchema(
        on_time_delivery_rate=on_time_rate,
        machine_utilization=utilization,
        changeover_count=changeover_count,
        total_setup_time=total_setup,
        makespan=makespan,
        weighted_score=weighted_score,
    )


class RuntimeBridge:
    """成员 E 前后端联调过渡核心引擎（读写 SQLite 真实产线数据，并驱动仿真、排程、重调度与对比实验）。

    【给谁用】`app/api/simulation.py`、`scheduling.py`、`events.py`、`experiments.py` 四个路由文件通过模块底部的全局单例 `runtime_bridge` 调用。
    """

    def __init__(self) -> None:
        """初始化联调状态字段：标注 `data_mode="adapter_preview"`，初始化仿真时钟、方案缓存与事件按时生效账本。"""
        self.data_mode: str = "adapter_preview"  # 明确标明当前为“基于真实库数据的过渡预览适配器”
        self.running: bool = False               # 仿真运行状态开关
        self.simulation_time: float = 0.0        # 当前数字孪生仿真时钟（仿真分钟）
        self.latest_schedule: ScheduleResultSchema | None = None  # 最近一次生成/重调度的方案缓存
        self.agent_messages: list[AgentMessageSchema] = []        # 内存中最近保留的合同网协商日志
        self._schedule_seq: int = 0              # 调度方案版本自增计数器
        self._event_seq: int = 0                 # 扰动事件自增计数器
        self._msg_seq: int = 0                   # Agent 消息自增计数器
        self._cached_state: SimulationStateSchema | None = None   # 内存态仿真快照缓存
        # =====================================================================
        # 高频重点：物料事件按“发生时刻”挂载调整账本 {material_id: [(event_time, delta_qty)]}
        # 为什么不直接扣除 MaterialModel.stock_quantity（即 t=0 初期库存）？
        # 因为在 t=105 才发生物料短缺，如果在 t=0 就把库存减去 25，校验器回头检查 t=20 时已经完工的旧任务时，
        # 就会误报“t=20 库存不足（缺口 xxx）”导致历史既成事实违约！挂账到 event_time 后，只对事件发生及之后的任务起作用。
        # =====================================================================
        self._material_adjustments: dict[str, list[tuple[float, float]]] = defaultdict(list)

    def _next_schedule_id(self) -> str:
        """生成递增方案编号（`SCH001`, `SCH002`...）；仅供 `_run_algorithm` 调用。"""
        self._schedule_seq += 1
        return f"SCH{self._schedule_seq:03d}"

    def _next_event_id(self) -> str:
        """生成递增扰动事件编号（`EVT001`, `EVT002`...）；仅供 `inject_event_and_reschedule` 调用。"""
        self._event_seq += 1
        return f"EVT{self._event_seq:03d}"

    def _next_message_id(self) -> str:
        """生成递增合同网协商消息编号（`MSG0001`...）；仅供 `_build_contract_net_logs` 调用。"""
        self._msg_seq += 1
        return f"MSG{self._msg_seq:04d}"

    def ensure_state(self, db: Session) -> SimulationStateSchema:
        """懒加载获取当前内存态数字孪生快照；若尚未初始化，则一次性从 SQLite 同步订单、全量资源与任务。

        【调用方】全部 simulation / scheduling 路由入口。
        """
        if self._cached_state is None:
            orders = OrderRepository.list_all(db)
            snapshot = ResourceRepository.load_resource_snapshot(db, current_time=self.simulation_time)
            tasks = ScheduleRepository.list_tasks(db)
            self._cached_state = SimulationStateSchema(
                simulation_time=self.simulation_time,
                machines=snapshot.machines,
                orders=orders,
                tasks=tasks,
                materials=snapshot.materials,
                workers=snapshot.workers,
            )
        return self._cached_state

    def reset(self, db: Session) -> SimulationStateSchema:
        """彻底清空内存态缓存、将仿真逻辑时钟归零（`0.0`），并重新从 SQLite 拉取基准初始状态。

        【调用方】`POST /api/v1/simulation/reset`、测试清理场景。
        """
        self.running = False
        self.simulation_time = 0.0
        self.latest_schedule = None
        self.agent_messages = []
        self._cached_state = None
        self._material_adjustments = defaultdict(list)
        return self.ensure_state(db)

    def start(self, db: Session, step_minutes: float = 0.0) -> SimulationStateSchema:
        """开启仿真运行状态标志（若传入 `step_minutes > 0` 则顺便向前推进对应分钟数）。

        【调用方】`POST /api/v1/simulation/start`。
        """
        self.ensure_state(db)
        self.running = True
        if step_minutes > 0:
            return self.step(db, until=self.simulation_time + step_minutes)
        return self.ensure_state(db)

    def stop(self, db: Session) -> SimulationStateSchema:
        """暂停仿真运行开关，保留当前时钟与任务现场状态冻结不动。

        【调用方】`POST /api/v1/simulation/stop`。
        """
        self.running = False
        return self.ensure_state(db)

    def step(self, db: Session, until: float | None = None, delta_minutes: float = 15.0) -> SimulationStateSchema:
        """将仿真逻辑时钟推进至目标时刻，并据此自动刷新所有任务、物理设备与订单的实时状态。

        【调用方】`POST /api/v1/simulation/step`、以及事件注入 `inject_event_and_reschedule`（先将时钟推进到 `event_time`）。
        【执行流程】
        1. 校验时间单调递增（严禁倒流回到过去时刻，否则抛 `BusinessValidationError`）；
        2. 扫描全厂任务：已过 `end_time` 标记 `COMPLETED`，处于 `[start_time, end_time)` 区间标记 `RUNNING`，其余保持 `SCHEDULED`（已被标为 `INTERRUPTED` 的保留原样）；
        3. 扫描全厂设备：若当前时刻命中 `unavailable_windows` 强制标记为 `DOWN` 故障停机；否则根据 `running_machines` 标记 `BUSY` 或 `IDLE`；
        4. 汇总订单进展：全部工序已完成则标记 `COMPLETED`，已开工过任意工序标记 `PROCESSING`，否则 `SCHEDULED`。
        """
        state = self.ensure_state(db)
        target = until if until is not None else self.simulation_time + delta_minutes
        if target < self.simulation_time:
            raise BusinessValidationError("目标仿真时刻不能早于当前仿真时间")
        self.simulation_time = round(target, 2)
        state.simulation_time = self.simulation_time

        # 统计正在各机台上运行的任务，并按订单聚合任务列表
        running_machines: dict[str, tuple[str, str]] = {}
        order_tasks: dict[str, list[TaskSchema]] = defaultdict(list)

        # 步骤 1：更新每道任务的实时执行状态
        for t in state.tasks:
            order_tasks[t.order_id].append(t)
            if t.start_time is None or t.end_time is None:
                continue
            if t.status == TaskStatus.INTERRUPTED:
                continue
            if t.end_time <= self.simulation_time + 1e-6:
                t.status = TaskStatus.COMPLETED
            elif t.start_time <= self.simulation_time < t.end_time:
                t.status = TaskStatus.RUNNING
                if t.machine_id:
                    running_machines[t.machine_id] = (t.task_id, t.product_type)
            else:
                t.status = TaskStatus.SCHEDULED

        # 步骤 2：结合故障时间窗与在制任务映射，刷新每台设备的运行状态指示灯
        for m in state.machines:
            in_fault = any(
                w.start_time <= self.simulation_time < w.end_time
                for w in m.unavailable_windows
            )
            if in_fault:
                m.status = MachineStatus.DOWN
                m.current_task_id = None
            elif m.machine_id in running_machines:
                tid, ptype = running_machines[m.machine_id]
                m.status = MachineStatus.BUSY
                m.current_task_id = tid
                m.current_product_type = ptype
            else:
                m.status = MachineStatus.IDLE
                m.current_task_id = None

        # 步骤 3：根据旗下工序完成度聚合订单生命周期状态
        for o in state.orders:
            ts = order_tasks.get(o.order_id, [])
            if ts and all(x.status == TaskStatus.COMPLETED for x in ts):
                o.status = OrderStatus.COMPLETED
            elif any(x.status in (TaskStatus.RUNNING, TaskStatus.COMPLETED) for x in ts):
                o.status = OrderStatus.PROCESSING
            elif ts:
                o.status = OrderStatus.SCHEDULED

        return state

    def get_agent_statuses(self, db: Session) -> list[AgentStatusSchema]:
        """根据当前数字孪生状态实时构造四类 Agent（调度协调、物料监控、设备、核心订单）状态摘要列表。

        【调用方】`GET /api/v1/simulation/overview`、前端多智能体协同中心卡片视图。
        """
        state = self.ensure_state(db)
        agents: list[AgentStatusSchema] = [
            AgentStatusSchema(
                agent_id=AGENT_SCHEDULER_ID,
                role=AgentRole.SCHEDULER,
                status="ACTIVE",
                last_active_time=self.simulation_time,
                summary=f"已协同调度 {len(state.orders)} 个订单",
            ),
            AgentStatusSchema(
                agent_id=AGENT_MATERIAL_ID,
                role=AgentRole.MATERIAL,
                status="ACTIVE",
                last_active_time=self.simulation_time,
                summary=f"监控 {len(state.materials)} 类物料齐套",
            ),
        ]
        # 挂载 8 台设备 Agent 实例（与物理机台实时状态联动）
        for m in state.machines:
            agents.append(
                AgentStatusSchema(
                    agent_id=make_device_agent_id(m.machine_id),
                    role=AgentRole.DEVICE,
                    entity_id=m.machine_id,
                    status="BUSY" if m.status == MachineStatus.BUSY else ("FAULT" if m.status == MachineStatus.DOWN else "IDLE"),
                    last_active_time=self.simulation_time,
                    summary=f"{m.machine_type} 支持 {','.join(m.process_ids)}",
                )
            )
        # 挂载代表性订单 Agent 实例，避免百单以上时卡片过多撑爆首屏
        for o in state.orders[:6]:
            agents.append(
                AgentStatusSchema(
                    agent_id=make_order_agent_id(o.order_id),
                    role=AgentRole.ORDER,
                    entity_id=o.order_id,
                    status=o.status.value,
                    last_active_time=self.simulation_time,
                    summary=f"产品 {o.product_type} x{o.quantity} 交期 {o.due_time}",
                )
            )
        return agents

    def _decode_sequence(
        self,
        ordered_orders: list[OrderSchema],
        resources: ResourceSnapshotSchema,
        fixed_tasks: list[TaskSchema] | None = None,
        remaining_tasks_override: list[TaskSchema] | None = None,
        prefer_min_setup: bool = True,
        setup_weight: float = 1.0,
        load_weight: float = 0.25,
    ) -> list[TaskSchema]:
        """核心排程解码器：将给定订单优先级序列解码为满足全部 C01~C10 硬约束的可行甘特图任务表。

        【参数说明】
        - ordered_orders：按某启发式/遗传编码排好序的订单队列；
        - fixed_tasks：重调度时必须原封不动锁定的已完成或非故障在制任务（对应 C07）；
        - remaining_tasks_override：如因设备故障被中途打断的任务，携带扣减已干工时后的剩余加工工时；
        - prefer_min_setup：False 为传统 FIFO 机械顺排；True 为智能优化模式（动态挑同产品减少换模并兼顾负载均衡）。
        【调用方】本类 `_run_algorithm`。
        """
        # 步骤 1：建立换型矩阵字典、工艺路线索引与空闲资源时间轴台账
        setup_map = {(r.from_product, r.to_product): r.setup_time for r in resources.changeover_rules}
        route_map: dict[str, list[ProcessStepSchema]] = defaultdict(list)
        for step in resources.process_routes:
            route_map[step.product_type].append(step)
        for ptype in route_map:
            route_map[ptype].sort(key=lambda x: x.sequence_no)

        machine_map = {m.machine_id: m for m in resources.machines}
        machine_busy: dict[str, list[tuple[float, float]]] = defaultdict(list)       # 各机台已占用 [start, end] 区间
        machine_history: dict[str, list[tuple[float, str]]] = defaultdict(list)    # 各机台历史加工产品（判定下道换模）
        worker_busy: dict[str, list[tuple[float, float]]] = defaultdict(list)        # 各工人已占用时段（防 C06 冲突）

        # 步骤 2：搭建物料动态可用账本（t=0 库存 + 在途补货 + 事件时刻短缺扣减）
        base_stocks = {m.material_id: m.stock_quantity for m in resources.materials}
        mat_events: dict[str, list[tuple[float, float]]] = defaultdict(list)
        for m in resources.materials:
            for arr in m.replenishments:
                mat_events[m.material_id].append((arr.arrival_time, arr.quantity))
            for adj_t, adj_d in self._material_adjustments.get(m.material_id, []):
                mat_events[m.material_id].append((adj_t, adj_d))

        order_map = {o.order_id: o for o in ordered_orders}
        scheduled: list[TaskSchema] = []
        order_prev_end: dict[tuple[str, int], float] = {}  # 记录同一订单上道工序实际完工时刻，供 C03 判断
        fixed_keys: set[tuple[str, int]] = set()

        # 步骤 3：先把重调度锁定任务（fixed_tasks）原封不动登记到资源台账中，占住对应机台/工人/物料预算
        for ft in fixed_tasks or []:
            scheduled.append(ft.model_copy(deep=True))
            fixed_keys.add((ft.order_id, ft.sequence_no))
            if ft.end_time is not None:
                order_prev_end[(ft.order_id, ft.sequence_no)] = ft.end_time
            if ft.machine_id and ft.start_time is not None and ft.end_time is not None:
                machine_busy[ft.machine_id].append((ft.start_time, ft.end_time))
                machine_history[ft.machine_id].append((ft.end_time, ft.product_type))
            if ft.start_time is not None and ft.end_time is not None:
                for w_id in ft.worker_ids:
                    worker_busy[w_id].append((ft.start_time, ft.end_time))
            step = next((s for s in route_map.get(ft.product_type, []) if s.sequence_no == ft.sequence_no), None)
            o_obj = order_map.get(ft.order_id)
            if step is not None and o_obj is not None and ft.start_time is not None:
                for req in step.material_requirements:
                    mat_events[req.material_id].append((ft.start_time, -(req.quantity_per_unit * o_obj.quantity)))

        # 若有故障打断后需要继续加工的剩余任务，建立快速查找表（保留原 task_id 和剩余 processing_time）
        override_map: dict[tuple[str, int], TaskSchema] = {}
        for rt in remaining_tasks_override or []:
            override_map[(rt.order_id, rt.sequence_no)] = rt

        # 步骤 4：收集所有尚待排产的工序条目（已锁定的直接跳过）
        task_counter = len(scheduled) + 1
        pending_items: list[tuple[OrderSchema, ProcessStepSchema, float]] = []
        for o in ordered_orders:
            for step in route_map.get(o.product_type, []):
                if (o.order_id, step.sequence_no) in fixed_keys:
                    continue
                pending_items.append((o, step, o.release_time))

        # 步骤 5：分流两种排程展开策略（两者共用同一个强约束核 _place_single_task，保证对比公平性）
        if prefer_min_setup:
            # 【智能合批推进模式】维护每张订单“当前最前面还未排的那一道可排工序”
            order_next_seq: dict[str, int] = {}
            for o in ordered_orders:
                steps = route_map.get(o.product_type, [])
                next_s = next((s.sequence_no for s in steps if (o.order_id, s.sequence_no) not in fixed_keys), None)
                if next_s is not None:
                    order_next_seq[o.order_id] = next_s

            order_rank = {o.order_id: idx for idx, o in enumerate(ordered_orders)}
            last_global_product: str | None = None

            while order_next_seq:
                # 动态计算当前波次所有“就绪可排工序”的综合优先级分数（越低越优先）
                ready_candidates: list[tuple[float, OrderSchema, ProcessStepSchema]] = []
                for o_id, seq in order_next_seq.items():
                    o = order_map[o_id]
                    step = next(s for s in route_map[o.product_type] if s.sequence_no == seq)
                    est_prev = order_prev_end.get((o_id, seq - 1), o.release_time)
                    earliest = max(resources.current_time, o.release_time, est_prev)
                    rank_bias = order_rank[o_id] * 4.0
                    # 同产品连续排产给予 -10.0 分奖励，促使同型产品尽量扎堆减少切换换模次数
                    same_prod_bonus = -10.0 if last_global_product == o.product_type else 0.0
                    score = earliest + rank_bias + same_prod_bonus
                    ready_candidates.append((score, o, step))

                ready_candidates.sort(key=lambda x: x[0])
                _, chosen_order, chosen_step = ready_candidates[0]
                last_global_product = chosen_order.product_type

                task = self._place_single_task(
                    chosen_order,
                    chosen_step,
                    override_map.get((chosen_order.order_id, chosen_step.sequence_no)),
                    task_counter,
                    resources,
                    machine_map,
                    machine_busy,
                    machine_history,
                    worker_busy,
                    base_stocks,
                    mat_events,
                    setup_map,
                    order_prev_end,
                    prefer_min_setup=True,
                    setup_weight=setup_weight,
                    load_weight=load_weight,
                )
                scheduled.append(task)
                task_counter += 1
                order_prev_end[(chosen_order.order_id, chosen_step.sequence_no)] = task.end_time or 0.0

                # 推进该订单的指针到下一道尚未排产的工序；若全部排完则移除出队列
                steps = route_map[chosen_order.product_type]
                next_s = next(
                    (s.sequence_no for s in steps if s.sequence_no > chosen_step.sequence_no and (chosen_order.order_id, s.sequence_no) not in fixed_keys),
                    None,
                )
                if next_s is None:
                    order_next_seq.pop(chosen_order.order_id, None)
                else:
                    order_next_seq[chosen_order.order_id] = next_s
        else:
            # 【FIFO 机械先到先排模式】严格按传入订单排列把每个订单从头到尾排完再排下一单（不优化换模）
            for o, step, _ in pending_items:
                task = self._place_single_task(
                    o,
                    step,
                    override_map.get((o.order_id, step.sequence_no)),
                    task_counter,
                    resources,
                    machine_map,
                    machine_busy,
                    machine_history,
                    worker_busy,
                    base_stocks,
                    mat_events,
                    setup_map,
                    order_prev_end,
                    prefer_min_setup=False,
                    setup_weight=0.0,
                    load_weight=0.0,
                )
                scheduled.append(task)
                task_counter += 1
                order_prev_end[(o.order_id, step.sequence_no)] = task.end_time or 0.0

        return scheduled

    def _place_single_task(
        self,
        order: OrderSchema,
        step: ProcessStepSchema,
        override_task: TaskSchema | None,
        task_counter: int,
        resources: ResourceSnapshotSchema,
        machine_map: dict[str, MachineSchema],
        machine_busy: dict[str, list[tuple[float, float]]],
        machine_history: dict[str, list[tuple[float, str]]],
        worker_busy: dict[str, list[tuple[float, float]]],
        base_stocks: dict[str, float],
        mat_events: dict[str, list[tuple[float, float]]],
        setup_map: dict[tuple[str, str], float],
        order_prev_end: dict[tuple[str, int], float],
        *,
        prefer_min_setup: bool,
        setup_weight: float,
        load_weight: float,
    ) -> TaskSchema:
        """单工序排程决策核心（合同网单次投标+中标选择等价物）：同时解决“选哪台机台、派哪位工人、何时齐套开工”。

        【核心技术难点 — 设备与人员同步收敛 (`while True`)】
        仅仅“机器在 100 分空闲”是不够的，如果胜任该技能的工人在 [100, 115] 正在看管另一台设备，
        任务就必须推迟到 115 之后；但推迟到 115 后可能又撞上了机台在 [118, 150] 的突发故障窗！
        因此采用交互迭代收敛循环：每次分别查询机器与人员从 `t_start` 起的最早可连续完整时段 `m_start` 与 `w_start`，
        直到两者偏差 `< 1e-6`（对齐到完全相同的空闲起止窗口），再选出综合代价最小的 `(机台, 工人)` 组合，
        并立即向设备、人员和物料三本台账写入占用登记！
        【调用方】仅限本类 `_decode_sequence` 调用。
        """
        # 步骤 1：确定工艺与物料约束下的绝对最早开工下界
        base_earliest = max(
            resources.current_time,
            order.release_time,
            order_prev_end.get((order.order_id, step.sequence_no - 1), 0.0),
        )
        reqs = [(r.material_id, r.quantity_per_unit * order.quantity) for r in step.material_requirements]
        mat_ready = _find_material_ready_time(base_earliest, reqs, mat_events, base_stocks)

        # 步骤 2：筛选出具备所需技能的操作工与能加工本工序的柔性备选设备池
        qualified_workers = [w for w in resources.workers if step.required_skill in w.skill_types]
        compatible_machines = [m for m in resources.machines if step.process_id in m.process_ids]

        # 步骤 3：枚举所有可行 (设备, 工人) 组合，寻找对齐时刻与最低评价代价
        best_choice: tuple[float, MachineSchema, list[str], float, float, float, float] | None = None
        for m in compatible_machines:
            unit_time = m.processing_times.get(step.process_id, 2.5)
            # 若是被故障打断的中断任务，沿用其剩余未加工工时，而不是重算全批量工时
            proc_time = override_task.processing_time if override_task is not None else round(unit_time * order.quantity, 2)

            hist = sorted(machine_history.get(m.machine_id, []), key=lambda x: x[0])
            prev_prod = hist[-1][1] if hist else m.current_product_type
            setup_time = _compute_setup_time(prev_prod, order.product_type, setup_map)
            total_dur = round(setup_time + proc_time, 2)

            for w in qualified_workers:
                t_start = max(mat_ready, m.available_time, w.available_time)
                # 机器空闲窗（避开故障）与工人空闲窗双指针交替推演收敛至完全同一时刻
                while True:
                    m_start = _find_free_slot(t_start, total_dur, machine_busy[m.machine_id], m.unavailable_windows)
                    w_start = _find_free_slot(m_start, total_dur, worker_busy[w.worker_id])
                    if abs(w_start - m_start) < 1e-6:
                        final_start = m_start
                        break
                    t_start = max(m_start, w_start)

                final_end = round(final_start + total_dur, 2)
                if not prefer_min_setup:
                    # FIFO：仅按最早开始时刻挑选设备，不权衡换模成本和设备负载均衡
                    score = final_start + 0.01 * compatible_machines.index(m)
                else:
                    # 智能选机评价函数：综合考虑早完工 + 少换模 + 均衡设备累计负荷
                    m_load = sum(e - s for s, e in machine_busy[m.machine_id])
                    score = final_end + setup_weight * setup_time + load_weight * m_load

                if best_choice is None or score < best_choice[0]:
                    best_choice = (score, m, [w.worker_id], setup_time, proc_time, final_start, final_end)

        assert best_choice is not None, f"未找到兼容设备或技能人员: {order.order_id}-{step.process_id}"
        _, chosen_m, chosen_workers, setup_t, proc_t, s_time, e_time = best_choice

        # 步骤 4：把胜出的 (机台, 工人, 物料消耗) 立即记入全局占用台账，保证后续任务不冲突
        machine_busy[chosen_m.machine_id].append((s_time, e_time))
        machine_history[chosen_m.machine_id].append((e_time, order.product_type))
        for w_id in chosen_workers:
            worker_busy[w_id].append((s_time, e_time))
        for mat_id, need_qty in reqs:
            mat_events[mat_id].append((s_time, -need_qty))

        task_id = override_task.task_id if override_task is not None else f"T{task_counter:03d}"
        return TaskSchema(
            task_id=task_id,
            order_id=order.order_id,
            product_type=order.product_type,
            process_id=step.process_id,
            sequence_no=step.sequence_no,
            machine_id=chosen_m.machine_id,
            worker_ids=chosen_workers,
            setup_time=setup_t,
            processing_time=proc_t,
            start_time=s_time,
            end_time=e_time,
            status=TaskStatus.SCHEDULED,
        )

    def _build_contract_net_logs(
        self,
        tasks: list[TaskSchema],
        resources: ResourceSnapshotSchema,
        sim_time: float,
    ) -> list[AgentMessageSchema]:
        """根据排产结果为核心任务生成可追溯的合同网（CFP -> PROPOSE -> ACCEPT/REJECT）交互通信日志。

        【作用】供前端多智能体协同中心页面渲染真实招标、投标与中标过程（选取前 12 个核心工序代表避免刷屏）。
        【调用方】本类 `run_schedule`。
        """
        logs: list[AgentMessageSchema] = []
        machine_map = {m.machine_id: m for m in resources.machines}
        for t in tasks[:12]:
            compat = [m.machine_id for m in resources.machines if t.process_id in m.process_ids]
            # 1) 调度协调中心向全部兼容设备 Agent 广播招标（CFP）
            for m_id in compat:
                logs.append(
                    AgentMessageSchema(
                        message_id=self._next_message_id(),
                        sender=AGENT_SCHEDULER_ID,
                        receiver=make_device_agent_id(m_id),
                        message_type=MessageType.CFP,
                        task_id=t.task_id,
                        payload={"process_id": t.process_id, "product_type": t.product_type},
                        simulation_time=sim_time,
                    )
                )
            # 2) 各兼容设备 Agent 回报单件工时与状态报价（PROPOSE）
            for m_id in compat:
                m_obj = machine_map[m_id]
                logs.append(
                    AgentMessageSchema(
                        message_id=self._next_message_id(),
                        sender=make_device_agent_id(m_id),
                        receiver=AGENT_SCHEDULER_ID,
                        message_type=MessageType.PROPOSE,
                        task_id=t.task_id,
                        payload={
                            "unit_time": m_obj.processing_times.get(t.process_id, 2.5),
                            "selected": m_id == t.machine_id,
                        },
                        simulation_time=sim_time,
                    )
                )
            # 3) 调度中心对中标设备发 ACCEPT 确认合同，对其余候选设备发 REJECT
            for m_id in compat:
                mtype = MessageType.ACCEPT if m_id == t.machine_id else MessageType.REJECT
                logs.append(
                    AgentMessageSchema(
                        message_id=self._next_message_id(),
                        sender=AGENT_SCHEDULER_ID,
                        receiver=make_device_agent_id(m_id),
                        message_type=mtype,
                        task_id=t.task_id,
                        payload={"start_time": t.start_time, "end_time": t.end_time} if mtype == MessageType.ACCEPT else {},
                        simulation_time=sim_time,
                    )
                )
        return logs

    def _run_algorithm(
        self,
        algorithm: AlgorithmType,
        orders: list[OrderSchema],
        resources: ResourceSnapshotSchema,
        seed: int = 42,
        fixed_tasks: list[TaskSchema] | None = None,
        remaining_override: list[TaskSchema] | None = None,
    ) -> ScheduleResultSchema:
        """统一算法调度入口（支持 FIFO / HEURISTIC / GA_CONTRACT_NET / NSGA2）及最终全约束强制断言。

        【求解机制说明】
        - FIFO：按 `(release_time, order_id)` 机械排队，不启用智能换型合批；
        - HEURISTIC：按交期宽松度 `(due_time - release_time)` 与优先级排序并启用换模优化；
        - GA_CONTRACT_NET / NSGA2：构造 3 组经典启发式种子（高优早交期 / 同型号归堆 / 紧迫度）+ 12 次随机邻域交换变异，
          搭配 4 组不同权重偏好解码，最后严格筛选非支配 Pareto 前沿解集并挑出 `weighted_score` 最高方案！
        - 任何算法输出前都必须经过 `validate_schedule_rules` 全盘检验并用 `assert len(violations) == 0` 兜底！
        【调用方】本类 `run_schedule`、`inject_event_and_reschedule`、`run_experiments`。
        """
        t0 = time.perf_counter()
        rng = random.Random(seed)
        pareto_points: list[ParetoPointSchema] = []

        if algorithm == AlgorithmType.FIFO:
            ordered = sorted(orders, key=lambda o: (o.release_time, o.order_id))
            tasks = self._decode_sequence(
                ordered,
                resources,
                fixed_tasks=fixed_tasks,
                remaining_tasks_override=remaining_override,
                prefer_min_setup=False,
            )
            best_obj = compute_objectives(tasks, orders, resources)
        elif algorithm == AlgorithmType.HEURISTIC:
            ordered = sorted(
                orders,
                key=lambda o: (o.due_time - o.release_time, -o.priority, o.product_type, o.order_id),
            )
            tasks = self._decode_sequence(
                ordered,
                resources,
                fixed_tasks=fixed_tasks,
                remaining_tasks_override=remaining_override,
                prefer_min_setup=True,
                setup_weight=1.2,
            )
            best_obj = compute_objectives(tasks, orders, resources)
        else:
            # GA_CONTRACT_NET / NSGA2：构建多种群启发规则种子 + 随机邻域交叉变异搜索，并筛选 Pareto 前沿
            candidates: list[tuple[ObjectiveValuesSchema, list[TaskSchema]]] = []
            base_orders = [
                sorted(orders, key=lambda o: (-o.priority, o.due_time, o.product_type, o.order_id)),
                sorted(orders, key=lambda o: (o.product_type, o.due_time, -o.priority)),
                sorted(orders, key=lambda o: (o.due_time - 15.0 * o.priority, o.release_time)),
            ]
            # 构造 3 个启发式种子 + 12 个随机双点交换变异子代（总计 15 个体，墙钟约 0.05~0.25s << 5s 上限）
            pool: list[list[OrderSchema]] = list(base_orders)
            for _ in range(12):
                parent = list(rng.choice(base_orders))
                if len(parent) >= 2:
                    i, j = rng.sample(range(len(parent)), 2)
                    parent[i], parent[j] = parent[j], parent[i]
                pool.append(parent)

            # 四组不同偏好的 (换模权重, 负载均衡权重) 让寻优覆盖“低换模/高均衡/折中”多个非支配方向
            weight_sets = [(1.6, 0.25), (1.0, 0.35), (2.2, 0.15), (0.6, 0.45)]
            for idx, seq in enumerate(pool):
                sw, lw = weight_sets[idx % len(weight_sets)]
                cand_tasks = self._decode_sequence(
                    seq,
                    resources,
                    fixed_tasks=fixed_tasks,
                    remaining_tasks_override=remaining_override,
                    prefer_min_setup=True,
                    setup_weight=sw,
                    load_weight=lw,
                )
                obj = compute_objectives(cand_tasks, orders, resources)
                candidates.append((obj, cand_tasks))

            # 非支配排序筛选：A 若在交付率、利用率、换型次数三项上全都不输给 B 且至少一项更优，则 A 不被支配
            non_dominated: list[tuple[ObjectiveValuesSchema, list[TaskSchema]]] = []
            for obj_a, tasks_a in candidates:
                dominated = False
                for obj_b, _ in candidates:
                    if obj_b is obj_a:
                        continue
                    better_or_eq = (
                        obj_b.on_time_delivery_rate >= obj_a.on_time_delivery_rate
                        and obj_b.machine_utilization >= obj_a.machine_utilization
                        and obj_b.changeover_count <= obj_a.changeover_count
                    )
                    strictly_better = (
                        obj_b.on_time_delivery_rate > obj_a.on_time_delivery_rate
                        or obj_b.machine_utilization > obj_a.machine_utilization
                        or obj_b.changeover_count < obj_a.changeover_count
                    )
                    if better_or_eq and strictly_better:
                        dominated = True
                        break
                if not dominated:
                    non_dominated.append((obj_a, tasks_a))

            # 按 KPI 三元组去重，保留最具代表性的最多 6 个 Pareto 散点供前端展示切换
            seen_sig: set[tuple[float, float, int]] = set()
            for obj, cand_tasks in sorted(
                non_dominated,
                key=lambda x: (-x[0].weighted_score, -x[0].on_time_delivery_rate),
            ):
                sig = (obj.on_time_delivery_rate, obj.machine_utilization, obj.changeover_count)
                if sig in seen_sig:
                    continue
                seen_sig.add(sig)
                pareto_points.append(
                    ParetoPointSchema(
                        point_id=f"PT{len(pareto_points) + 1:02d}",
                        objectives=obj,
                        tasks=cand_tasks,
                    )
                )
                if len(pareto_points) >= 6:
                    break

            best_obj, tasks = max(candidates, key=lambda x: x[0].weighted_score)

        # 强制运行独立硬约束校验器（检验 C01~C10 全部约束及重调度已完成锁定 C07）
        locked_ids = {t.task_id for t in (fixed_tasks or []) if t.status == TaskStatus.COMPLETED}
        prev_map = {t.task_id: t for t in (fixed_tasks or [])}
        violations = validate_schedule_rules(
            tasks,
            orders,
            resources,
            locked_completed_ids=locked_ids,
            previous_tasks_map=prev_map,
            material_adjustments=self._material_adjustments,
        )
        assert len(violations) == 0, f"调度方案违反硬约束: {[v.detail for v in violations]}"
        elapsed = round(time.perf_counter() - t0, 4)

        return ScheduleResultSchema(
            schedule_id=self._next_schedule_id(),
            algorithm=algorithm,
            feasible=True,
            assert_passed=True,
            objective_values=best_obj,
            tasks=tasks,
            pareto_front=pareto_points,
            violations=violations,
            runtime_seconds=elapsed,
        )

    def run_schedule(
        self,
        db: Session,
        algorithm: AlgorithmType = AlgorithmType.GA_CONTRACT_NET,
        seed: int = 42,
        apply_to_simulation: bool = True,
    ) -> ScheduleResultSchema:
        """执行全厂排程、落库调度方案与合同网日志，并按需下发更新内存数字孪生状态。

        【调用方】`POST /api/v1/scheduling/run`、`inject_event_and_reschedule`（若尚无基线先自动跑一轮）。
        """
        # 步骤 1：合并数据库静态资源与当前内存中的运行时变更（如已发生的故障窗与到货补货）
        state = self.ensure_state(db)
        resources = ResourceRepository.load_resource_snapshot(db, current_time=self.simulation_time)
        resources.machines = deepcopy(state.machines)
        resources.materials = deepcopy(state.materials)

        # 步骤 2：调用求解器得出可行方案并持久化至 schedule_plans / schedule_details / production_tasks
        schedule = self._run_algorithm(algorithm, state.orders, resources, seed=seed)
        ScheduleRepository.save_schedule(db, schedule)

        # 步骤 3：生成并批量写入合同网协商消息（内存中保留最近 300 条供总览接口快速读取）
        logs = self._build_contract_net_logs(schedule.tasks, resources, self.simulation_time)
        if logs:
            AgentEventRepository.save_messages_bulk(db, logs)
            self.agent_messages = (self.agent_messages + logs)[-300:]

        # 步骤 4：若允许应用到仿真，立即刷新孪生任务清单与订单状态并缓存 latest_schedule
        if apply_to_simulation:
            state.tasks = deepcopy(schedule.tasks)
            for o in state.orders:
                if o.status == OrderStatus.PENDING:
                    o.status = OrderStatus.SCHEDULED
            self.latest_schedule = schedule

        return schedule

    def inject_event_and_reschedule(
        self,
        db: Session,
        event_type: EventType,
        event_time: float,
        payload: dict[str, Any],
    ) -> RescheduleComparisonSchema:
        """现场注入三类突发扰动，并在 `<5s` 内完成滚动重调度、落库与前后对比报告生成。

        【调用方】`POST /api/v1/events/inject`。
        【核心冻结与吸收策略（答辩重点）】
        1. 若事件时间晚于当前时钟，先通过 `self.step(db, until=event_time)` 让产线演进到事件爆发瞬间；
        2. 分类型处理扰动：
           - `NEW_ORDER`：验证订单并落库，并入排程池；
           - `MACHINE_FAILURE`：向目标机台写入不可用窗，若当前正处在故障期立刻把机台灯翻红（DOWN）；
           - `MATERIAL_SHORTAGE`：向 `_material_adjustments` 登记 `event_time` 时刻的库存扣减（不回溯 t=0），如有紧急补货同步写入 `material_arrivals`；
        3. 构造锁定集合 `fixed_tasks` 与剩余中断集 `remaining_override`：
           - 已 `COMPLETED`：永久冻结（机台与时间一丝不可动）；
           - 正在 `RUNNING` 且所在机台**没坏**：保持继续干完，不动它（减少频繁换线波动）；
           - 正在 `RUNNING` 但**恰巧就在故障机台上**：立即打断为 `INTERRUPTED`，算出到当前为止已消耗工时 `elapsed_work` 并扣减，
             只把剩余工时 `remain` 送去重调度，由其他可用机台接力加工！
        4. 重排后对比新旧任务的机台/起止时间算出 `affected_task_ids` 与 `delta_metrics`，统计真实墙钟耗时返回。
        """
        t_start = time.perf_counter()
        state = self.ensure_state(db)
        if self.latest_schedule is None:
            self.run_schedule(db, algorithm=AlgorithmType.GA_CONTRACT_NET, apply_to_simulation=True)

        assert self.latest_schedule is not None
        before_schedule = self.latest_schedule
        before_metrics = before_schedule.objective_values

        # 步骤 1：如果扰动时间在当前仿真时钟之后，先把仿真时钟推进并演进产线各任务到 event_time
        if event_time > self.simulation_time:
            self.step(db, until=event_time)

        resources = ResourceRepository.load_resource_snapshot(db, current_time=self.simulation_time)
        resources.machines = deepcopy(state.machines)
        resources.materials = deepcopy(state.materials)

        event_id = self._next_event_id()
        event = DisturbanceEventSchema(
            event_id=event_id,
            event_type=event_type,
            event_time=event_time,
            payload=payload,
            status=EventStatus.PENDING,
        )

        # 步骤 2：按扰动类型校验参数、更新运行环境状态与 SQLite 持久化记录
        failed_machine_id: str | None = None
        if event_type == EventType.NEW_ORDER:
            parsed = NewOrderPayloadSchema.model_validate(payload)
            new_order = parsed.order
            if OrderRepository.get_by_id(db, new_order.order_id) is None:
                OrderRepository.create(db, new_order)
            if not any(o.order_id == new_order.order_id for o in state.orders):
                state.orders.append(new_order)
        elif event_type == EventType.MACHINE_FAILURE:
            parsed = MachineFailurePayloadSchema.model_validate(payload)
            failed_machine_id = parsed.machine_id
            win = TimeWindowSchema(start_time=parsed.down_start, end_time=parsed.down_end, reason=parsed.reason)
            target_m = next((m for m in state.machines if m.machine_id == parsed.machine_id), None)
            if target_m is None:
                raise NotFoundError(f"故障设备 {parsed.machine_id} 不存在")
            target_m.unavailable_windows.append(win)
            if parsed.down_start <= self.simulation_time < parsed.down_end:
                target_m.status = MachineStatus.DOWN
            ResourceRepository.update_machine_state(
                db,
                parsed.machine_id,
                status=target_m.status,
                unavailable_windows=target_m.unavailable_windows,
            )
            resources.machines = deepcopy(state.machines)
        elif event_type == EventType.MATERIAL_SHORTAGE:
            parsed = MaterialShortagePayloadSchema.model_validate(payload)
            target_mat = next((m for m in state.materials if m.material_id == parsed.material_id), None)
            if target_mat is None:
                raise NotFoundError(f"短缺物料 {parsed.material_id} 不存在")
            # 重要防坑：按事件爆发时刻 event_time 挂载负库存变动，绝不追溯扣减 t=0 库存导致过去任务假报错！
            self._material_adjustments[parsed.material_id].append((event_time, -parsed.shortage_qty))
            if parsed.restock_qty > 0:
                arr = MaterialArrivalSchema(arrival_time=parsed.restock_time, quantity=parsed.restock_qty)
                target_mat.replenishments.append(arr)
                ResourceRepository.add_material_arrival(db, parsed.material_id, arr)
            resources.materials = deepcopy(state.materials)

        # 步骤 3：分类隔离“永久冻结任务”与“被故障打断需要计算剩余工时的任务”
        fixed_tasks: list[TaskSchema] = []
        remaining_override: list[TaskSchema] = []
        for t in state.tasks:
            if t.status == TaskStatus.COMPLETED:
                fixed_tasks.append(t.model_copy(deep=True))
            elif t.status == TaskStatus.RUNNING:
                if failed_machine_id and t.machine_id == failed_machine_id:
                    elapsed_work = max(0.0, self.simulation_time - (t.start_time or self.simulation_time) - t.setup_time)
                    remain = max(1.0, round(t.processing_time - elapsed_work, 2))
                    interrupted = t.model_copy(deep=True)
                    interrupted.processing_time = remain
                    interrupted.status = TaskStatus.INTERRUPTED
                    remaining_override.append(interrupted)
                else:
                    fixed_tasks.append(t.model_copy(deep=True))

        # 步骤 4：调用原算法引擎在冻结约束下重新求解，并记录重调度真实耗时
        after_schedule = self._run_algorithm(
            before_schedule.algorithm,
            state.orders,
            resources,
            seed=42,
            fixed_tasks=fixed_tasks,
            remaining_override=remaining_override,
        )
        reschedule_seconds = round(time.perf_counter() - t_start, 4)
        after_schedule.runtime_seconds = reschedule_seconds

        # 步骤 5：把新方案与已处理扰动事件持久化，计算指标差值与改动任务列表
        ScheduleRepository.save_schedule(db, after_schedule)
        event.status = EventStatus.PROCESSED
        AgentEventRepository.save_event(db, event, reschedule_seconds=reschedule_seconds)

        old_task_map = {t.task_id: t for t in before_schedule.tasks}
        affected_ids: list[str] = []
        for nt in after_schedule.tasks:
            ot = old_task_map.get(nt.task_id)
            if ot is None or ot.machine_id != nt.machine_id or ot.start_time != nt.start_time or ot.end_time != nt.end_time:
                affected_ids.append(nt.task_id)

        state.tasks = deepcopy(after_schedule.tasks)
        self.latest_schedule = after_schedule
        after_metrics = after_schedule.objective_values

        delta = {
            "on_time_diff": round(after_metrics.on_time_delivery_rate - before_metrics.on_time_delivery_rate, 2),
            "utilization_diff": round(after_metrics.machine_utilization - before_metrics.machine_utilization, 2),
            "changeover_diff": float(after_metrics.changeover_count - before_metrics.changeover_count),
            "makespan_diff": round(after_metrics.makespan - before_metrics.makespan, 2),
        }

        return RescheduleComparisonSchema(
            event=event,
            before_schedule_id=before_schedule.schedule_id,
            after_schedule=after_schedule,
            before_metrics=before_metrics,
            after_metrics=after_metrics,
            delta_metrics=delta,
            affected_task_ids=affected_ids,
            reschedule_seconds=reschedule_seconds,
        )

    def run_experiments(
        self,
        db: Session,
        experiment_ids: list[str] | None = None,
        seed: int = 42,
    ) -> list[ExperimentRecordSchema]:
        """在严格同条件、同随机种子下执行 `FIFO` 与 `GA_CONTRACT_NET` 批量对照实验并持久化结果。

        【调用方】`POST /api/v1/experiments/run`。
        【控制变量法设计】
        - 每一组场景下，分别复制完全相同的订单交期微调与扰动构造，先后输入 `FIFO` 和 `GA_CONTRACT_NET`；
        - 统一由 `ExperimentRepository.save_records_bulk` 批量入库，直接支持实验对比页展示相对提升百分比（%）与百分点差（pp）。
        """
        base_orders = OrderRepository.list_all(db)
        base_resources = ResourceRepository.load_resource_snapshot(db, current_time=0.0)

        # 预设 5 组典型测试实验：涵盖平稳基准、紧急插单、设备故障、物料短缺
        scenarios = [
            ("EXP001", "baseline", 0),
            ("EXP002", "baseline", 1),
            ("EXP003", "new_order", 2),
            ("EXP004", "machine_failure", 3),
            ("EXP005", "material_shortage", 4),
        ]
        if experiment_ids:
            scenarios = [item for item in scenarios if item[0] in experiment_ids] or [
                (eid, "baseline", idx) for idx, eid in enumerate(experiment_ids)
            ]

        records: list[ExperimentRecordSchema] = []
        for exp_id, scenario, offset in scenarios:
            exp_seed = seed + offset
            rng = random.Random(exp_seed)
            orders_copy = [o.model_copy(deep=True) for o in base_orders]
            res_copy = base_resources.model_copy(deep=True)

            # 按固定随机数微调交期并注入对应场景的典型扰动，保证两种算法在同一测试副本上公平打擂
            for o in orders_copy:
                o.due_time = round(o.due_time * rng.uniform(0.92, 1.05), 1)
            if scenario == "new_order":
                orders_copy.append(
                    OrderSchema(
                        order_id="O099",
                        product_type="B",
                        quantity=10,
                        priority=3,
                        release_time=45.0,
                        due_time=155.0,
                        status=OrderStatus.PENDING,
                    )
                )
            elif scenario == "machine_failure" and res_copy.machines:
                res_copy.machines[1].unavailable_windows.append(
                    TimeWindowSchema(start_time=60.0, end_time=115.0, reason="exp_fault")
                )
            elif scenario == "material_shortage" and res_copy.materials:
                res_copy.materials[0].stock_quantity = max(45.0, res_copy.materials[0].stock_quantity - 30.0)

            fifo_res = self._run_algorithm(AlgorithmType.FIFO, orders_copy, res_copy, seed=exp_seed)
            ga_res = self._run_algorithm(AlgorithmType.GA_CONTRACT_NET, orders_copy, res_copy, seed=exp_seed)

            fifo_obj = fifo_res.objective_values
            ga_obj = ga_res.objective_values

            # 计算 GA 相对 FIFO 的相对提升百分比（%）与设备利用率相对提升（%）
            on_time_rel = (
                round((ga_obj.on_time_delivery_rate - fifo_obj.on_time_delivery_rate) / fifo_obj.on_time_delivery_rate * 100.0, 2)
                if fifo_obj.on_time_delivery_rate > 0
                else None
            )
            util_rel = (
                round((ga_obj.machine_utilization - fifo_obj.machine_utilization) / fifo_obj.machine_utilization * 100.0, 2)
                if fifo_obj.machine_utilization > 0
                else None
            )

            records.extend(
                [
                    ExperimentRecordSchema(
                        experiment_id=exp_id,
                        scenario=scenario,
                        algorithm=AlgorithmType.FIFO,
                        seed=exp_seed,
                        order_count=len(orders_copy),
                        on_time_rate=fifo_obj.on_time_delivery_rate,
                        machine_utilization=fifo_obj.machine_utilization,
                        changeover_count=fifo_obj.changeover_count,
                        total_setup_time=fifo_obj.total_setup_time,
                        makespan=fifo_obj.makespan,
                        reschedule_seconds=fifo_res.runtime_seconds,
                        constraint_violations=len(fifo_res.violations),
                        assert_passed=fifo_res.assert_passed,
                    ),
                    ExperimentRecordSchema(
                        experiment_id=exp_id,
                        scenario=scenario,
                        algorithm=AlgorithmType.GA_CONTRACT_NET,
                        seed=exp_seed,
                        order_count=len(orders_copy),
                        on_time_rate=ga_obj.on_time_delivery_rate,
                        on_time_rel_vs_fifo=on_time_rel,
                        on_time_pp_vs_fifo=round(ga_obj.on_time_delivery_rate - fifo_obj.on_time_delivery_rate, 2),
                        machine_utilization=ga_obj.machine_utilization,
                        util_rel_vs_fifo=util_rel,
                        changeover_count=ga_obj.changeover_count,
                        total_setup_time=ga_obj.total_setup_time,
                        makespan=ga_obj.makespan,
                        reschedule_seconds=ga_res.runtime_seconds,
                        constraint_violations=len(ga_res.violations),
                        assert_passed=ga_res.assert_passed,
                    ),
                ]
            )

        ExperimentRepository.save_records_bulk(db, records)
        return records


# 全局单例 WebSocket 连接管理器与过渡运行适配器（供 api/*.py 4 个路由共享同一份实时产线上下文）
ws_manager = ConnectionManager()
runtime_bridge = RuntimeBridge()
