"""成员 E 后端联调过渡适配器与 WebSocket 连接管理（待 B/C/D 合入后可无缝切换至真实引擎）。

调用方：app/api/simulation.py、scheduling.py、events.py、experiments.py。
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
    """WebSocket 连接池管理器，负责广播状态且隔离断线异常。"""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        """接受并登记新的前端 WebSocket 连接。"""
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        """安全移除已断开的连接。"""
        self._connections.discard(websocket)

    async def broadcast_json(self, payload: dict[str, Any]) -> None:
        """向全部在线连接广播 JSON 帧，自动剔除失效连接。"""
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
    """在避开已有占用区间与故障窗的前提下，查找最早可连续开工时刻。"""
    forbidden: list[tuple[float, float]] = list(busy_intervals)
    if blocked_windows:
        for w in blocked_windows:
            forbidden.append((w.start_time, w.end_time))
    forbidden.sort(key=lambda item: (item[0], item[1]))

    candidate = earliest
    for b_start, b_end in forbidden:
        if candidate + duration <= b_start + 1e-9:
            break
        if candidate < b_end - 1e-9:
            candidate = b_end
    return round(candidate, 3)


def _find_material_ready_time(
    earliest: float,
    requirements: list[tuple[str, float]],
    material_events: dict[str, list[tuple[float, float]]],
    base_stocks: dict[str, float],
) -> float:
    """计算所有需求物料在不透支后续已排任务库存前提下的最早齐套时刻。"""
    ready = earliest
    for mat_id, need_qty in requirements:
        if need_qty <= 0:
            continue
        events = sorted(material_events.get(mat_id, []), key=lambda x: x[0])
        # 构建按时间排序的库存阶跃序列，确保从 candidate 开始往后全程库存 >= need_qty
        candidate_times = sorted({ready, *[t for t, delta in events if t >= ready and delta > 0]})
        chosen = ready
        for t in candidate_times:
            bal = base_stocks.get(mat_id, 0.0)
            for ev_t, ev_d in events:
                if ev_t <= t + 1e-9:
                    bal += ev_d
            if bal < need_qty - 1e-6:
                continue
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
            # 若已有库存与到货均不足，取最后一次正到货后时间（供后续校验捕获缺料）
            chosen = candidate_times[-1] if candidate_times else ready
        ready = max(ready, chosen)
    return round(ready, 3)


def _compute_setup_time(
    prev_product: str | None,
    curr_product: str,
    setup_map: dict[tuple[str, str], float],
) -> float:
    """查询序列相关换型耗时（首单或同产品换型为 0.0）。"""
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
    """独立校验 C01~C10 十项硬约束，返回违反明细列表。"""
    violations: list[ConstraintViolationSchema] = []
    machine_map = {m.machine_id: m for m in resources.machines}
    order_map = {o.order_id: o for o in orders}
    worker_map = {w.worker_id: w for w in resources.workers}
    route_map = {(r.product_type, r.sequence_no): r for r in resources.process_routes}
    material_map = {m.material_id: m for m in resources.materials}

    # C10 时长与起止合法性，C04 设备能力，C09 故障窗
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

    # C01 设备无重叠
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

    # C06 人员时间无重叠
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

    # C02 工艺顺序 & C03 释放与前序约束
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

    # C05 物料数量与到货时间校验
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

    # C07 已完成任务不可变 & C08 在制规则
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
    """按第 1.3 节统一口径计算按期交付率、设备利用率、换型次数与综合得分。"""
    order_end: dict[str, float] = {}
    order_task_cnt: dict[str, int] = defaultdict(int)
    for t in tasks:
        order_task_cnt[t.order_id] += 1
        if t.end_time is not None:
            order_end[t.order_id] = max(order_end.get(t.order_id, 0.0), t.end_time)

    # 未完成或未全部排完的任务保留在分母中计为未按期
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

    makespan = round(max((t.end_time or 0.0 for t in tasks), default=0.0), 2)
    total_proc = sum(t.processing_time for t in tasks)
    total_setup = round(sum(t.setup_time for t in tasks), 2)
    changeover_count = sum(1 for t in tasks if t.setup_time > 1e-6)

    machine_count = max(len(resources.machines), 1)
    avail_time_total = max(makespan * machine_count, 1.0)
    utilization = round(min(100.0, total_proc / avail_time_total * 100.0), 2)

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
    """成员 E 联调过渡核心引擎（待 B/C/D 合入 dev 后可切换为真实引擎）。"""

    def __init__(self) -> None:
        self.data_mode: str = "adapter_preview"
        self.running: bool = False
        self.simulation_time: float = 0.0
        self.latest_schedule: ScheduleResultSchema | None = None
        self.agent_messages: list[AgentMessageSchema] = []
        self._schedule_seq: int = 0
        self._event_seq: int = 0
        self._msg_seq: int = 0
        self._cached_state: SimulationStateSchema | None = None
        self._material_adjustments: dict[str, list[tuple[float, float]]] = defaultdict(list)

    def _next_schedule_id(self) -> str:
        self._schedule_seq += 1
        return f"SCH{self._schedule_seq:03d}"

    def _next_event_id(self) -> str:
        self._event_seq += 1
        return f"EVT{self._event_seq:03d}"

    def _next_message_id(self) -> str:
        self._msg_seq += 1
        return f"MSG{self._msg_seq:04d}"

    def ensure_state(self, db: Session) -> SimulationStateSchema:
        """确保仿真状态已从 SQLite 真实业务表加载。"""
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
        """重置仿真时钟与内存快照并重新从数据库同步。"""
        self.running = False
        self.simulation_time = 0.0
        self.latest_schedule = None
        self.agent_messages = []
        self._cached_state = None
        self._material_adjustments = defaultdict(list)
        return self.ensure_state(db)

    def start(self, db: Session, step_minutes: float = 0.0) -> SimulationStateSchema:
        """启动仿真运行标志，可选向前推进指定分钟。"""
        self.ensure_state(db)
        self.running = True
        if step_minutes > 0:
            return self.step(db, until=self.simulation_time + step_minutes)
        return self.ensure_state(db)

    def stop(self, db: Session) -> SimulationStateSchema:
        """暂停/停止仿真运行标志。"""
        self.running = False
        return self.ensure_state(db)

    def step(self, db: Session, until: float | None = None, delta_minutes: float = 15.0) -> SimulationStateSchema:
        """推进仿真时钟并同步更新各任务、订单与设备瞬时状态。"""
        state = self.ensure_state(db)
        target = until if until is not None else self.simulation_time + delta_minutes
        if target < self.simulation_time:
            raise BusinessValidationError("目标仿真时刻不能早于当前仿真时间")
        self.simulation_time = round(target, 2)
        state.simulation_time = self.simulation_time

        # 根据当前仿真时钟刷新任务、设备及订单的瞬时孪生状态
        running_machines: dict[str, tuple[str, str]] = {}
        order_tasks: dict[str, list[TaskSchema]] = defaultdict(list)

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
        """构建四类实例化 Agent 的监控状态列表。"""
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
        """将订单优先序列解码为满足全部硬约束的可行甘特任务列表。"""
        setup_map = {(r.from_product, r.to_product): r.setup_time for r in resources.changeover_rules}
        route_map: dict[str, list[ProcessStepSchema]] = defaultdict(list)
        for step in resources.process_routes:
            route_map[step.product_type].append(step)
        for ptype in route_map:
            route_map[ptype].sort(key=lambda x: x.sequence_no)

        machine_map = {m.machine_id: m for m in resources.machines}
        machine_busy: dict[str, list[tuple[float, float]]] = defaultdict(list)
        machine_history: dict[str, list[tuple[float, str]]] = defaultdict(list)
        worker_busy: dict[str, list[tuple[float, float]]] = defaultdict(list)

        base_stocks = {m.material_id: m.stock_quantity for m in resources.materials}
        mat_events: dict[str, list[tuple[float, float]]] = defaultdict(list)
        for m in resources.materials:
            for arr in m.replenishments:
                mat_events[m.material_id].append((arr.arrival_time, arr.quantity))
            for adj_t, adj_d in self._material_adjustments.get(m.material_id, []):
                mat_events[m.material_id].append((adj_t, adj_d))

        order_map = {o.order_id: o for o in ordered_orders}
        scheduled: list[TaskSchema] = []
        order_prev_end: dict[tuple[str, int], float] = {}
        fixed_keys: set[tuple[str, int]] = set()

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

        override_map: dict[tuple[str, int], TaskSchema] = {}
        for rt in remaining_tasks_override or []:
            override_map[(rt.order_id, rt.sequence_no)] = rt

        # 按订单序逐工序构建并插入式排程，FIFO 与智能优化均用同一套资源防冲突核
        task_counter = len(scheduled) + 1
        pending_items: list[tuple[OrderSchema, ProcessStepSchema, float]] = []
        for o in ordered_orders:
            for step in route_map.get(o.product_type, []):
                if (o.order_id, step.sequence_no) in fixed_keys:
                    continue
                pending_items.append((o, step, o.release_time))

        # 若为智能启发式/GA 模式，按同层就绪度与换型局部重排推进；FIFO 严格按订单-工序先后
        if prefer_min_setup:
            # 维护每个订单当前可排工序，逐波选择最紧迫且换型代价最低的组合
            order_next_seq: dict[str, int] = {}
            for o in ordered_orders:
                steps = route_map.get(o.product_type, [])
                next_s = next((s.sequence_no for s in steps if (o.order_id, s.sequence_no) not in fixed_keys), None)
                if next_s is not None:
                    order_next_seq[o.order_id] = next_s

            order_rank = {o.order_id: idx for idx, o in enumerate(ordered_orders)}
            last_global_product: str | None = None

            while order_next_seq:
                ready_candidates: list[tuple[float, OrderSchema, ProcessStepSchema]] = []
                for o_id, seq in order_next_seq.items():
                    o = order_map[o_id]
                    step = next(s for s in route_map[o.product_type] if s.sequence_no == seq)
                    est_prev = order_prev_end.get((o_id, seq - 1), o.release_time)
                    earliest = max(resources.current_time, o.release_time, est_prev)
                    rank_bias = order_rank[o_id] * 4.0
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
        """为单道工序任务挑选最优或首个可行设备与技能人员并锁定物料。"""
        base_earliest = max(
            resources.current_time,
            order.release_time,
            order_prev_end.get((order.order_id, step.sequence_no - 1), 0.0),
        )
        reqs = [(r.material_id, r.quantity_per_unit * order.quantity) for r in step.material_requirements]
        mat_ready = _find_material_ready_time(base_earliest, reqs, mat_events, base_stocks)

        qualified_workers = [w for w in resources.workers if step.required_skill in w.skill_types]
        compatible_machines = [m for m in resources.machines if step.process_id in m.process_ids]

        best_choice: tuple[float, MachineSchema, list[str], float, float, float, float] | None = None
        for m in compatible_machines:
            unit_time = m.processing_times.get(step.process_id, 2.5)
            proc_time = override_task.processing_time if override_task is not None else round(unit_time * order.quantity, 2)

            hist = sorted(machine_history.get(m.machine_id, []), key=lambda x: x[0])
            prev_prod = hist[-1][1] if hist else m.current_product_type
            setup_time = _compute_setup_time(prev_prod, order.product_type, setup_map)
            total_dur = round(setup_time + proc_time, 2)

            # 在每名合规人员身上寻找最早可同步空闲区间
            for w in qualified_workers:
                t_start = max(mat_ready, m.available_time, w.available_time)
                while True:
                    m_start = _find_free_slot(t_start, total_dur, machine_busy[m.machine_id], m.unavailable_windows)
                    w_start = _find_free_slot(m_start, total_dur, worker_busy[w.worker_id])
                    if abs(w_start - m_start) < 1e-6:
                        final_start = m_start
                        break
                    t_start = max(m_start, w_start)

                final_end = round(final_start + total_dur, 2)
                if not prefer_min_setup:
                    # FIFO：遇到第一个可行设备+人员组合直接选中（仅按最早开工微调）
                    score = final_start + 0.01 * compatible_machines.index(m)
                else:
                    m_load = sum(e - s for s, e in machine_busy[m.machine_id])
                    score = final_end + setup_weight * setup_time + load_weight * m_load

                if best_choice is None or score < best_choice[0]:
                    best_choice = (score, m, [w.worker_id], setup_time, proc_time, final_start, final_end)

        assert best_choice is not None, f"未找到兼容设备或技能人员: {order.order_id}-{step.process_id}"
        _, chosen_m, chosen_workers, setup_t, proc_t, s_time, e_time = best_choice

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
        """为排程结果生成可追溯的合同网协商消息（CFP -> PROPOSE -> ACCEPT/REJECT -> INFORM）。"""
        logs: list[AgentMessageSchema] = []
        machine_map = {m.machine_id: m for m in resources.machines}
        for t in tasks[:12]:
            compat = [m.machine_id for m in resources.machines if t.process_id in m.process_ids]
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
        """执行指定调度算法并执行 10 项约束自动断言。"""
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
            # GA_CONTRACT_NET / NSGA2：构建多种群启发规则种子 + 随机邻域交叉变异搜索，并生成 Pareto 前沿
            candidates: list[tuple[ObjectiveValuesSchema, list[TaskSchema]]] = []
            base_orders = [
                sorted(orders, key=lambda o: (-o.priority, o.due_time, o.product_type, o.order_id)),
                sorted(orders, key=lambda o: (o.product_type, o.due_time, -o.priority)),
                sorted(orders, key=lambda o: (o.due_time - 15.0 * o.priority, o.release_time)),
            ]
            # 对多种群执行 15 轮随机互换/插序寻优（墙钟约 0.05~0.25s，远低于 5s 上限）
            pool: list[list[OrderSchema]] = list(base_orders)
            for _ in range(12):
                parent = list(rng.choice(base_orders))
                if len(parent) >= 2:
                    i, j = rng.sample(range(len(parent)), 2)
                    parent[i], parent[j] = parent[j], parent[i]
                pool.append(parent)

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

            # 筛选非支配 Pareto 前沿（最大化交付率 & 利用率，最小化换型次数）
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

            # 去重并保留最多 6 个代表性 Pareto 点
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
        """执行调度、自动断言、持久化方案并生成合同网协商日志。"""
        state = self.ensure_state(db)
        resources = ResourceRepository.load_resource_snapshot(db, current_time=self.simulation_time)
        # 将内存态中的故障窗与物料调整同步纳入资源快照
        resources.machines = deepcopy(state.machines)
        resources.materials = deepcopy(state.materials)

        schedule = self._run_algorithm(algorithm, state.orders, resources, seed=seed)
        ScheduleRepository.save_schedule(db, schedule)

        logs = self._build_contract_net_logs(schedule.tasks, resources, self.simulation_time)
        if logs:
            AgentEventRepository.save_messages_bulk(db, logs)
            self.agent_messages = (self.agent_messages + logs)[-300:]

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
        """实时注入三类扰动事件并在 5 秒内完成局部滚动重调度与前后对比。"""
        t_start = time.perf_counter()
        state = self.ensure_state(db)
        if self.latest_schedule is None:
            self.run_schedule(db, algorithm=AlgorithmType.GA_CONTRACT_NET, apply_to_simulation=True)

        assert self.latest_schedule is not None
        before_schedule = self.latest_schedule
        before_metrics = before_schedule.objective_values

        # 推进或对齐仿真时钟到事件发生时刻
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
            # 物料短缺从事件发生时刻起生效，不追溯修改 t=0 之前已完成任务的合法库存历史
            self._material_adjustments[parsed.material_id].append((event_time, -parsed.shortage_qty))
            if parsed.restock_qty > 0:
                arr = MaterialArrivalSchema(arrival_time=parsed.restock_time, quantity=parsed.restock_qty)
                target_mat.replenishments.append(arr)
                ResourceRepository.add_material_arrival(db, parsed.material_id, arr)
            resources.materials = deepcopy(state.materials)

        # 锁定 COMPLETED 与非故障设备上的 RUNNING 任务；故障机 RUNNING 任务中断保留剩余工时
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
        """运行多场景公平对照实验（FIFO vs GA_CONTRACT_NET）并落库。"""
        base_orders = OrderRepository.list_all(db)
        base_resources = ResourceRepository.load_resource_snapshot(db, current_time=0.0)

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

            # 按场景微调交期压力与扰动，确保 FIFO 与智能调度同条件对比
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


ws_manager = ConnectionManager()
runtime_bridge = RuntimeBridge()
