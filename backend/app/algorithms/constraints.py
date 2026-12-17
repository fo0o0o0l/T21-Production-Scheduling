# -*- coding: utf-8 -*-
"""成员 D —— C01~C10 十项产线硬约束独立校验器。

【模块定位】
本模块是"防作弊"的核心：任何算法产出的排程方案在返回前都必须经过本校验器逐条核验，
返回空的违约列表才代表方案 100% 可落地。校验完全独立于求解器，可直接对任意
ScheduleResultSchema 复检（供 assert_schedule_valid 与实验模块调用）。

【十项约束】
- C01 设备无重叠：同一设备任意两任务加工区间不得交叉；
- C02 工艺路线顺序：同订单 sequence_no 必须从 1 连续递增；
- C03 释放与前序：首道工序 >= 订单 release_time，后续 >= 前道 end_time；
- C04 设备工艺能力：task.process_id 必须在 machine.process_ids 中；
- C05 物料齐套：按时间轴累加期初库存、到货、事件调整与开工扣料，任何时刻不得为负；
- C06 人员技能与时间：持证人数达标、技能匹配且同一工人时间不重叠；
- C07 已完成任务锁定：重调度后 COMPLETED 任务的设备/起止时间不可变；
- C08 在制任务规则：非故障设备 RUNNING 任务不被中断；故障设备被中断任务只重排剩余工时；
- C09 故障时间窗禁排：任务区间不得与设备 unavailable_windows 重叠；
- C10 时长合法性：processing_time > 0、setup_time >= 0，且 end_time = start_time + setup_time + processing_time
  （start_time 已含换型，规范 §5.4 统一口径）。

【依赖边界】只依赖 A 公共契约（schemas/constants），不依赖 engine/B/C/database。
"""

from __future__ import annotations

from collections import defaultdict

from app.core.constants import TaskStatus
from app.schemas import (
    ConstraintViolationSchema,
    MachineSchema,
    OrderSchema,
    ProcessStepSchema,
    ResourceSnapshotSchema,
    TaskSchema,
)

_EPS = 1e-5


def validate_constraints(
    tasks: list[TaskSchema],
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    locked_completed_ids: set[str] | None = None,
    previous_tasks_map: dict[str, TaskSchema] | None = None,
    material_adjustments: dict[str, list[tuple[float, float]]] | None = None,
    in_progress_tasks: dict[str, TaskSchema] | None = None,
    failed_machines: set[str] | None = None,
    event_time: float | None = None,
) -> list[ConstraintViolationSchema]:
    """逐条核验 C01~C10，返回违约明细列表（空列表代表全部通过）。

    :param tasks: 待校验的排程任务列表。
    :param orders: 订单集合（提供 release_time / due_time / 数量）。
    :param resources: 资源快照（设备/人员/工艺路线/物料）。
    :param locked_completed_ids: 重调度中需冻结的已完成任务 ID 集合（C07）。
    :param previous_tasks_map: 冻结任务的重调度前快照（C07 对比用）。
    :param material_adjustments: {(material_id): [(event_time, delta)]} 事件挂账物料调整（C05）。
    :param in_progress_tasks: 重调度前全部任务快照（按实时 status 覆盖），用于 C08 在制任务规则校验。
    :param failed_machines: 本次扰动中发生故障的设备集合（C08 区分"非故障设备不可中断"与"故障设备只重排剩余工时"）。
    :param event_time: 扰动发生的仿真时刻（C08 计算已被加工掉的工时）。
    :return: 违约清单，每项含 rule_id / rule_name / task_id / detail。
    """
    violations: list[ConstraintViolationSchema] = []
    machine_map = {m.machine_id: m for m in resources.machines}
    order_map = {o.order_id: o for o in orders}
    worker_map = {w.worker_id: w for w in resources.workers}
    route_map = {(r.product_type, r.sequence_no): r for r in resources.process_routes}
    material_map = {m.material_id: m for m in resources.materials}

    # 步骤 1：逐任务基础校验 C10 / C04 / C09 / C06(技能与人数)
    for t in tasks:
        # 统一口径（规范 §5.4）：start_time 已含换型，end_time = start_time + setup_time + processing_time。
        duration_ok = (
            t.start_time is not None
            and t.end_time is not None
            and abs((t.end_time - t.start_time) - (t.setup_time + t.processing_time)) <= 1e-3
        )
        if (t.processing_time <= 0 or t.setup_time < 0 or t.start_time is None
                or t.end_time is None or t.end_time < t.start_time or not duration_ok):
            violations.append(_v(
                "C10", "时长合法性", t.task_id,
                f"任务 {t.task_id} 工时或起止时间非法（end-start 应等于 setup+processing）",
            ))
            continue

        m = machine_map.get(t.machine_id or "")
        if m is None or t.process_id not in m.process_ids:
            violations.append(_v("C04", "设备工艺能力", t.task_id,
                                 f"设备 {t.machine_id} 不具备工序 {t.process_id} 加工能力"))
        else:
            for win in m.unavailable_windows:
                if not (t.end_time <= win.start_time + 1e-6 or t.start_time >= win.end_time - 1e-6):
                    violations.append(_v("C09", "故障时间窗禁排", t.task_id,
                                         f"任务与设备 {m.machine_id} 不可用窗 [{win.start_time},{win.end_time}] 重叠"))

        step = route_map.get((t.product_type, t.sequence_no))
        if step is not None:
            if len(t.worker_ids) < step.required_workers or any(
                wid not in worker_map or step.required_skill not in worker_map[wid].skill_types
                for wid in t.worker_ids
            ):
                violations.append(_v("C06", "人员技能与人数", t.task_id,
                                     f"任务 {t.task_id} 分配人员 {t.worker_ids} 不满足技能 {step.required_skill}"))

    # 步骤 2：按设备分组校验 C01（同设备前后任务时间窗不重叠）
    by_machine: dict[str, list[TaskSchema]] = defaultdict(list)
    for t in tasks:
        if t.machine_id and t.start_time is not None and t.end_time is not None:
            by_machine[t.machine_id].append(t)
    for m_id, m_tasks in by_machine.items():
        m_tasks.sort(key=lambda x: (x.start_time or 0.0, x.end_time or 0.0))
        for prev, curr in zip(m_tasks, m_tasks[1:]):
            if (prev.end_time or 0.0) > (curr.start_time or 0.0) + _EPS:
                violations.append(_v("C01", "设备无重叠", curr.task_id,
                                     f"设备 {m_id} 上任务 {prev.task_id} 与 {curr.task_id} 时间重叠"))

    # 步骤 3：按工人分组校验 C06（同一工人同一时刻不跨机台分身）
    by_worker: dict[str, list[TaskSchema]] = defaultdict(list)
    for t in tasks:
        if t.start_time is not None and t.end_time is not None:
            for wid in t.worker_ids:
                by_worker[wid].append(t)
    for wid, w_tasks in by_worker.items():
        w_tasks.sort(key=lambda x: (x.start_time or 0.0, x.end_time or 0.0))
        for prev, curr in zip(w_tasks, w_tasks[1:]):
            if (prev.end_time or 0.0) > (curr.start_time or 0.0) + _EPS:
                violations.append(_v("C06", "人员时间不重叠", curr.task_id,
                                     f"人员 {wid} 上任务 {prev.task_id} 与 {curr.task_id} 时间重叠"))

    # 步骤 4：按订单分组校验 C02（工序号连续）与 C03（释放/前序约束）
    by_order: dict[str, list[TaskSchema]] = defaultdict(list)
    for t in tasks:
        by_order[t.order_id].append(t)
    for o_id, o_tasks in by_order.items():
        o_tasks.sort(key=lambda x: x.sequence_no)
        order = order_map.get(o_id)
        for idx, t in enumerate(o_tasks):
            if t.sequence_no != idx + 1:
                violations.append(_v("C02", "工艺路线顺序", t.task_id,
                                     f"订单 {o_id} 工序序号不连续: {t.sequence_no}"))
            if idx == 0 and order is not None and t.start_time is not None:
                if t.start_time < order.release_time - _EPS:
                    violations.append(_v("C03", "订单释放约束", t.task_id,
                                         f"任务 {t.task_id} 早于订单释放时间 {order.release_time}"))
            if idx > 0 and t.start_time is not None and o_tasks[idx - 1].end_time is not None:
                if t.start_time < o_tasks[idx - 1].end_time - _EPS:
                    violations.append(_v("C03", "前序工序完成约束", t.task_id,
                                         f"任务 {t.task_id} 早于前道工序结束时间"))

    # 步骤 5：按物料构建事件时间线校验 C05（齐套与库存守恒）
    # 排序键 (ev_t, -ev_d)：同一瞬间到货/期初(+) 优先于消耗(-)，防整点顺序误判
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
            mat_timeline[req.material_id].append(
                (t.start_time, -(req.quantity_per_unit * order.quantity))
            )
    for mat_id, evs in mat_timeline.items():
        evs.sort(key=lambda x: (x[0], -x[1]))
        bal = 0.0
        for ev_t, ev_d in evs:
            bal += ev_d
            if bal < -1e-4:
                violations.append(_v("C05", "物料齐套约束", None,
                                     f"物料 {mat_id} 在时刻 {ev_t:.1f} 库存不足（缺口 {-bal:.2f}）"))
                break

    # 步骤 6：动态重调度冻结校验 C07（已完成任务的机台与时间不可变更）
    if locked_completed_ids and previous_tasks_map:
        curr_map = {t.task_id: t for t in tasks}
        for tid in locked_completed_ids:
            old_t = previous_tasks_map.get(tid)
            new_t = curr_map.get(tid)
            if old_t is None or new_t is None:
                continue
            if (old_t.machine_id != new_t.machine_id or old_t.start_time != new_t.start_time
                    or old_t.end_time != new_t.end_time):
                violations.append(_v("C07", "已完成任务锁定", tid,
                                     f"已完成任务 {tid} 在重调度后被非法修改"))

    # 步骤 7：C08 在制任务独立校验。
    # - 非故障设备上的 RUNNING 任务：物理上仍在机台加工，重调度后机台与起止时间必须完全不变；
    # - 故障设备上的 RUNNING 任务：允许打断并改派/顺延，但只能重排剩余加工工时，不得整段重做。
    if in_progress_tasks:
        failed = failed_machines or set()
        curr_map = {t.task_id: t for t in tasks}
        for tid, prev in in_progress_tasks.items():
            if prev.status != TaskStatus.RUNNING:
                continue
            new_t = curr_map.get(tid)
            if new_t is None:
                violations.append(_v("C08", "在制任务规则", tid,
                                     f"在制任务 {tid} 在重调度后丢失"))
                continue
            if (prev.machine_id or "") not in failed:
                if (new_t.machine_id != prev.machine_id
                        or new_t.start_time != prev.start_time
                        or new_t.end_time != prev.end_time):
                    violations.append(_v("C08", "在制任务规则", tid,
                                         f"非故障设备 {prev.machine_id} 上的在制任务 {tid} 被非法中断/改派"))
            else:
                expected_remaining = prev.processing_time
                if event_time is not None and prev.start_time is not None:
                    elapsed = max(0.0, event_time - prev.start_time - prev.setup_time)
                    expected_remaining = max(1.0, prev.processing_time - elapsed)
                if new_t.processing_time > expected_remaining + 0.01:
                    violations.append(_v(
                        "C08", "在制任务规则", tid,
                        f"故障设备 {prev.machine_id} 上的中断任务 {tid} 未按剩余工时重排"
                        f"（应 <= {expected_remaining:.2f}，实际 {new_t.processing_time:.2f}）",
                    ))

    return violations


def _v(rule_id: str, rule_name: str, task_id: str | None, detail: str) -> ConstraintViolationSchema:
    """构造一条 ConstraintViolationSchema（A 的公共契约）。"""
    return ConstraintViolationSchema(rule_id=rule_id, rule_name=rule_name, task_id=task_id, detail=detail)
