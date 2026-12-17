# -*- coding: utf-8 -*-
"""成员 D —— 调度算法与批量实验七个强类型公共入口（规范 §7.3）。

【七个入口】
run_fifo / run_heuristic / optimize / validate_schedule / assert_schedule_valid /
reschedule / calculate_metrics

【分层边界】
只依赖 A 公共契约（schemas/constants）与本包 decoder/constraints/objectives/genetic；
不依赖 engine/B/C/database、不直接操作 ORM 或 FastAPI 路由。

【关键设计】
- 三个求解入口（FIFO/启发式/GA）共用同一个 decode_sequence 强约束核，保证对比公平性；
- 任何方案返回前都强制跑 validate_constraints 全盘校验并填入 violations / assert_passed；
- reschedule 在 5 秒墙钟内锁定 COMPLETED 与非故障 RUNNING 任务，对故障中断任务按剩余工时重排，
  并返回前后 KPI 差值与受影响任务列表。
"""

from __future__ import annotations

import time
from typing import Any

from app.algorithms.constraints import validate_constraints
from app.algorithms.decoder import decode_sequence
from app.algorithms.genetic import solve
from app.algorithms.objectives import compute_objectives
from app.core.constants import AlgorithmType, EventType, TaskStatus
from app.schemas import (
    ConstraintViolationSchema,
    DisturbanceEventSchema,
    MachineFailurePayloadSchema,
    MaterialShortagePayloadSchema,
    NewOrderPayloadSchema,
    ObjectiveValuesSchema,
    OrderSchema,
    RescheduleComparisonSchema,
    ResourceSnapshotSchema,
    ScheduleResultSchema,
    SimulationStateSchema,
    TaskSchema,
    TimeWindowSchema,
)

RULE_NAMES: dict[str, str] = {
    "C01": "设备无重叠", "C02": "工艺路线顺序", "C03": "释放与前序约束",
    "C04": "设备工艺能力", "C05": "物料数量与到货时间", "C06": "人员技能与时间不冲突",
    "C07": "已完成任务不可变", "C08": "在制任务规则", "C09": "故障时间窗禁止排程",
    "C10": "时长合法性",
}


def _algorithm_of(config: dict | None, default: AlgorithmType) -> AlgorithmType:
    """从可选配置中解析算法枚举（允许传 AlgorithmType 或字符串）。"""
    if not config:
        return default
    raw = config.get("algorithm", default)
    return raw if isinstance(raw, AlgorithmType) else AlgorithmType(str(raw))


def _build_result(
    tasks: list[TaskSchema],
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    algorithm: AlgorithmType,
    runtime: float,
    schedule_id: str,
    pareto: list | None = None,
    material_adjustments: dict[str, list[tuple[float, float]]] | None = None,
    locked_completed_ids: set[str] | None = None,
    previous_tasks_map: dict[str, TaskSchema] | None = None,
    in_progress_tasks: dict[str, TaskSchema] | None = None,
    failed_machines: set[str] | None = None,
    event_time: float | None = None,
) -> ScheduleResultSchema:
    """统一组装返回信封：强制全约束校验 + KPI 计算 + 方案 ID。"""
    violations = validate_constraints(
        tasks,
        orders,
        resources,
        locked_completed_ids=locked_completed_ids,
        previous_tasks_map=previous_tasks_map,
        material_adjustments=material_adjustments,
        in_progress_tasks=in_progress_tasks,
        failed_machines=failed_machines,
        event_time=event_time,
    )
    obj = compute_objectives(tasks, orders, resources)
    return ScheduleResultSchema(
        schedule_id=schedule_id,
        algorithm=algorithm,
        feasible=len(violations) == 0,
        assert_passed=len(violations) == 0,
        objective_values=obj,
        tasks=tasks,
        pareto_front=pareto or [],
        violations=violations,
        runtime_seconds=round(runtime, 4),
    )


# ------------------------------------------------------------------
# 入口一：FIFO 基准调度
# ------------------------------------------------------------------
def run_fifo(
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    config: dict | None = None,
) -> ScheduleResultSchema:
    """生成规则式 FIFO 基准调度方案（按到达时刻+订单号机械排队，执行 C01~C10 断言）。"""
    t0 = time.perf_counter()
    mat_adj = (config or {}).get("material_adjustments")
    ordered = sorted(orders, key=lambda o: (o.release_time, o.order_id))
    tasks = decode_sequence(ordered, resources, prefer_min_setup=False, material_adjustments=mat_adj)
    return _build_result(
        tasks, list(orders), resources, AlgorithmType.FIFO,
        time.perf_counter() - t0, "SCH_FIFO", material_adjustments=mat_adj,
    )


# ------------------------------------------------------------------
# 入口二：启发式调度（EDD/ATC + 最小换型）
# ------------------------------------------------------------------
def run_heuristic(
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    config: dict | None = None,
) -> ScheduleResultSchema:
    """生成考虑交期紧迫度与换型成本的启发式方案（多规则组合择优 + 最小换型合批）。

    为避免单一 EDD 规则在非流水工艺路线上退化，本入口在 EDD / 优先级+交期 / 同型号归堆 /
    短单优先 / FIFO 五组经典规则中分别解码，按统一口径 weighted_score 取最优；
    同时保留机械 FIFO 方案作为兜底，保证启发式综合分不低于 FIFO 基线。
    """
    t0 = time.perf_counter()
    mat_adj = (config or {}).get("material_adjustments")
    rule_orders = [
        sorted(orders, key=lambda o: (o.due_time - o.release_time, -o.priority, o.product_type, o.order_id)),
        sorted(orders, key=lambda o: (-o.priority, o.due_time, o.order_id)),
        sorted(orders, key=lambda o: (o.product_type, o.due_time, o.order_id)),
        sorted(orders, key=lambda o: (o.quantity, o.due_time, o.order_id)),
        sorted(orders, key=lambda o: (o.release_time, o.order_id)),
    ]
    best_tasks: list[TaskSchema] | None = None
    best_obj: ObjectiveValuesSchema | None = None
    for ordered in rule_orders:
        candidate = decode_sequence(
            ordered, resources, prefer_min_setup=True, setup_weight=1.6,
            material_adjustments=mat_adj,
        )
        obj = compute_objectives(candidate, orders, resources)
        if best_obj is None or obj.weighted_score > best_obj.weighted_score:
            best_tasks, best_obj = candidate, obj
    # 机械 FIFO 兜底：保证启发式不会劣于规则基线。
    fifo_tasks = decode_sequence(
        sorted(orders, key=lambda o: (o.release_time, o.order_id)),
        resources, prefer_min_setup=False, material_adjustments=mat_adj,
    )
    fifo_obj = compute_objectives(fifo_tasks, orders, resources)
    if best_obj is None or fifo_obj.weighted_score > best_obj.weighted_score:
        best_tasks = fifo_tasks
    return _build_result(
        best_tasks or [], list(orders), resources, AlgorithmType.HEURISTIC,
        time.perf_counter() - t0, "SCH_HEUR", material_adjustments=mat_adj,
    )


# ------------------------------------------------------------------
# 入口三：GA + 合同网多目标优化
# ------------------------------------------------------------------
def optimize(
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    candidate_bids: dict[str, list] | None = None,
    config: dict | None = None,
) -> ScheduleResultSchema:
    """运行 GA/NSGA-II 多目标优化，返回最优方案与 Pareto 前沿。

    ``candidate_bids`` 为成员 C 合同网收集的设备投标报价，解码器会按 (order_id, sequence_no)
    将其与待排工序对齐，并让投标得分真正参与兼容机台的选择打分。

    :param orders: 订单集合。
    :param resources: 资源快照。
    :param candidate_bids: 合同网候选投标（可选）。
    :param config: 可选配置（algorithm / seed / weights / material_adjustments / ga_* 等）。
    :return: 最优调度方案（含 pareto_front）。
    """
    t0 = time.perf_counter()
    cfg = config or {}
    algo = _algorithm_of(cfg, AlgorithmType.GA_CONTRACT_NET)
    seed = int(cfg.get("seed", 42))
    mat_adj = cfg.get("material_adjustments")
    tasks, _, pareto = solve(
        list(orders),
        resources,
        algorithm=algo,
        seed=seed,
        material_adjustments=mat_adj,
        candidate_bids=candidate_bids,
        population_size=int(cfg.get("population_size", 24)),
        generations=int(cfg.get("generations", 18)),
        crossover_rate=float(cfg.get("crossover_rate", 0.9)),
        mutation_rate=float(cfg.get("mutation_rate", 0.3)),
        elite_size=int(cfg.get("elite_size", 3)),
        local_search_rounds=int(cfg.get("local_search_rounds", 0)),
    )
    return _build_result(
        tasks, list(orders), resources, algo,
        time.perf_counter() - t0, "SCH_GA", pareto=pareto, material_adjustments=mat_adj,
    )


# ------------------------------------------------------------------
# 入口四/五：独立约束校验与自动断言
# ------------------------------------------------------------------
def validate_schedule(
    schedule: ScheduleResultSchema,
    resources: ResourceSnapshotSchema,
    orders: list[OrderSchema] | None = None,
) -> list[ConstraintViolationSchema]:
    """独立校验 C01~C10 硬约束，返回违约清单（空列表代表 0% 违反）。

    订单信息优先使用调用方传入的 ``orders``；未传时从任务反推最小订单对象，
    保证对任意来源的方案（D/C/E）都能复检。
    """
    order_list = list(orders) if orders is not None else _orders_from_schedule(schedule)
    return validate_constraints(schedule.tasks, order_list, resources)


def assert_schedule_valid(
    schedule: ScheduleResultSchema,
    resources: ResourceSnapshotSchema,
    orders: list[OrderSchema] | None = None,
) -> None:
    """自动断言封装：存在任何约束违反时抛出 AssertionError（落实助教"必须断言"提示）。"""
    violations = validate_schedule(schedule, resources, orders)
    if violations:
        details = "; ".join(f"{v.rule_id} {v.detail}" for v in violations[:10])
        raise AssertionError(f"调度方案未通过硬约束断言（{len(violations)} 项）: {details}")


# ------------------------------------------------------------------
# 入口六：5 秒内动态重调度与前后对比
# ------------------------------------------------------------------
def reschedule(
    current_state: SimulationStateSchema,
    previous_schedule: ScheduleResultSchema,
    event: DisturbanceEventSchema,
    resources: ResourceSnapshotSchema,
    config: dict | None = None,
) -> RescheduleComparisonSchema:
    """注入扰动后在 5 秒内生成可行局部重调度方案，并返回完整前后对比。

    【冻结与吸收策略（答辩重点）】
    - COMPLETED 任务永久冻结（C07）；
    - 非故障设备上的 RUNNING 任务保持继续，冻结；
    - 故障设备上的 RUNNING 任务打断为剩余工时（扣除已加工部分），重新排产；
    - 新订单事件把新单并入订单池；物料短缺按事件时刻挂账扣减（不回溯 t=0）。

    :param current_state: 事件时刻的孪生状态快照（含任务实时状态）。
    :param previous_schedule: 扰动前的基线方案。
    :param event: 扰动事件。
    :param resources: 资源快照（会被事件就地更新：故障窗 / 物料调整）。
    :param config: 可选配置（algorithm / seed）。
    :return: RescheduleComparisonSchema 前后对比报告。
    """
    t0 = time.perf_counter()
    seed = int((config or {}).get("seed", 42))
    before_obj = compute_objectives(previous_schedule.tasks, current_state.orders, resources)

    # 复制资源快照，避免就地修改污染调用方传参；对齐当前事件发生时刻为重排下界
    work_resources = resources.model_copy(deep=True)
    work_resources.current_time = max(work_resources.current_time, event.event_time)
    orders = [o.model_copy(deep=True) for o in current_state.orders]
    prior_adjustments = (config or {}).get("material_adjustments") or {}
    material_adjustments: dict[str, list[tuple[float, float]]] = {
        k: list(v) for k, v in prior_adjustments.items()
    }
    failed_machine: str | None = None

    # 步骤 1：按事件类型更新运行环境与订单池
    if event.event_type == EventType.MACHINE_FAILURE:
        parsed = MachineFailurePayloadSchema.model_validate(event.payload or {})
        failed_machine = parsed.machine_id
        win = TimeWindowSchema(start_time=parsed.down_start, end_time=parsed.down_end, reason=parsed.reason)
        target = next((m for m in work_resources.machines if m.machine_id == parsed.machine_id), None)
        if target is None:
            raise ValueError(f"故障设备 {parsed.machine_id} 不存在")
        target.unavailable_windows.append(win)
    elif event.event_type == EventType.MATERIAL_SHORTAGE:
        parsed = MaterialShortagePayloadSchema.model_validate(event.payload or {})
        material_adjustments.setdefault(parsed.material_id, []).append(
            (event.event_time, -parsed.shortage_qty)
        )
        if parsed.restock_qty > 0:
            target_mat = next((m for m in work_resources.materials if m.material_id == parsed.material_id), None)
            if target_mat is not None:
                from app.schemas import MaterialArrivalSchema
                target_mat.replenishments.append(
                    MaterialArrivalSchema(arrival_time=parsed.restock_time, quantity=parsed.restock_qty)
                )
    elif event.event_type == EventType.NEW_ORDER:
        parsed = NewOrderPayloadSchema.model_validate(event.payload or {})
        new_order = parsed.order
        if not any(o.order_id == new_order.order_id for o in orders):
            orders.append(new_order)

    # 步骤 2：分类冻结任务与故障中断的剩余任务
    fixed_tasks: list[TaskSchema] = []
    remaining_override: list[TaskSchema] = []
    for t in previous_schedule.tasks:
        live = next((s for s in current_state.tasks if s.task_id == t.task_id), None)
        status = live.status if live is not None else t.status
        if status == TaskStatus.COMPLETED:
            fixed_tasks.append(t.model_copy(deep=True))
        elif status == TaskStatus.RUNNING:
            if failed_machine and t.machine_id == failed_machine:
                elapsed = max(0.0, event.event_time - (t.start_time or event.event_time) - t.setup_time)
                remain = max(1.0, round(t.processing_time - elapsed, 2))
                interrupted = t.model_copy(deep=True)
                interrupted.processing_time = remain
                interrupted.status = TaskStatus.INTERRUPTED
                remaining_override.append(interrupted)
            else:
                fixed_tasks.append(t.model_copy(deep=True))
        # SCHEDULED / WAITING 等未开工任务自然进入重排

    # 步骤 3：在冻结约束与物料账本下重新解码，并同步检查 C07 已完成任务不可变
    ordered = sorted(orders, key=lambda o: (-o.priority, o.due_time, o.order_id))
    after_tasks = decode_sequence(
        ordered,
        work_resources,
        fixed_tasks=fixed_tasks,
        remaining_override=remaining_override,
        prefer_min_setup=True,
        setup_weight=1.2,
        material_adjustments=material_adjustments,
    )
    elapsed = time.perf_counter() - t0
    locked_completed_ids = {t.task_id for t in fixed_tasks if t.status == TaskStatus.COMPLETED}
    prev_tasks_map = {t.task_id: t for t in fixed_tasks}
    # C08 需要重调度前全部任务的真实在制状态：以孪生状态中的实时 status 覆盖旧方案快照。
    live_status = {s.task_id: s.status for s in current_state.tasks}
    in_progress_tasks: dict[str, TaskSchema] = {}
    for t in previous_schedule.tasks:
        snap = t.model_copy(deep=True)
        if t.task_id in live_status:
            snap.status = live_status[t.task_id]
        in_progress_tasks[t.task_id] = snap
    failed_machines = {failed_machine} if failed_machine else set()
    after_schedule = _build_result(
        after_tasks,
        orders,
        work_resources,
        previous_schedule.algorithm,
        elapsed,
        f"{previous_schedule.schedule_id}_R",
        material_adjustments=material_adjustments,
        locked_completed_ids=locked_completed_ids,
        previous_tasks_map=prev_tasks_map,
        in_progress_tasks=in_progress_tasks,
        failed_machines=failed_machines,
        event_time=event.event_time,
    )
    after_obj = after_schedule.objective_values

    # 步骤 4：KPI 差值 + 受影响任务列表
    delta = {
        "on_time_diff": round(after_obj.on_time_delivery_rate - before_obj.on_time_delivery_rate, 2),
        "utilization_diff": round(after_obj.machine_utilization - before_obj.machine_utilization, 2),
        "changeover_diff": float(after_obj.changeover_count - before_obj.changeover_count),
        "makespan_diff": round(after_obj.makespan - before_obj.makespan, 2),
    }
    before_map = {t.task_id: t for t in previous_schedule.tasks}
    affected: list[str] = []
    after_map = {t.task_id: t for t in after_tasks}
    for nt in after_schedule.tasks:
        ot = before_map.get(nt.task_id)
        if ot is None or (ot.machine_id, ot.start_time, ot.end_time) != (nt.machine_id, nt.start_time, nt.end_time):
            affected.append(nt.task_id)
    # 基线中存在、但新方案中已消失的任务 ID 也计为受影响
    for tid in {t.task_id for t in previous_schedule.tasks} - set(after_map):
        affected.append(tid)

    return RescheduleComparisonSchema(
        event=event,
        before_schedule_id=previous_schedule.schedule_id,
        after_schedule=after_schedule,
        before_metrics=before_obj,
        after_metrics=after_obj,
        delta_metrics=delta,
        affected_task_ids=sorted(set(affected)),
        reschedule_seconds=round(elapsed, 4),
    )


# ------------------------------------------------------------------
# 入口七：统一口径 KPI 重算
# ------------------------------------------------------------------
def calculate_metrics(
    schedule: ScheduleResultSchema,
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
) -> ObjectiveValuesSchema:
    """按统一口径独立重算方案的 KPI（不信任方案自带的指标，防作弊）。"""
    return compute_objectives(schedule.tasks, list(orders), resources)


# ------------------------------------------------------------------
# 内部辅助
# ------------------------------------------------------------------
def _orders_from_schedule(schedule: ScheduleResultSchema) -> list[OrderSchema]:
    """从任务列表反推最小订单对象（供独立校验/指标计算在缺少真实订单时使用）。"""
    by_order: dict[str, list[TaskSchema]] = {}
    for t in schedule.tasks:
        by_order.setdefault(t.order_id, []).append(t)
    orders: list[OrderSchema] = []
    for oid, tasks in by_order.items():
        release = min((t.start_time for t in tasks if t.start_time is not None), default=0.0)
        due = max((t.end_time for t in tasks if t.end_time is not None), default=release + 1.0)
        orders.append(OrderSchema(
            order_id=oid,
            product_type=tasks[0].product_type,
            quantity=max(1, int(max((t.processing_time for t in tasks), default=1))),
            release_time=float(release),
            due_time=float(due) + 1.0,
        ))
    return orders
