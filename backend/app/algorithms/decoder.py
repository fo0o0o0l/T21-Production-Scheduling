# -*- coding: utf-8 -*-
"""成员 D —— 排程解码器：把订单优先级序列解码为满足 C01~C10 的可行甘特图。

【模块定位】
解码器是遗传算法染色体（工序排列 + 设备选择双段编码）到实际排程方案的桥梁。
给定一组排好序的订单与产线资源快照，解码器逐工序做三件事：
1. 选机台：从具备工序能力的设备池中挑综合代价最小的（考虑完工时刻、换模、负载均衡）；
2. 派人员：选具备所需技能且时间不冲突的工人；
3. 定时点：在避开前序完成、订单释放、物料齐套、设备故障窗的前提下做左移插空。

【口径约定】沿用 A 的公共契约 TaskSchema：``start_time`` 为整道工序（含换模）的起点，
``end_time - start_time == setup_time + processing_time``，净加工时长为 ``processing_time``。
本口径与 E 的 RuntimeBridge、KPI 计算与甘特图渲染完全一致。

【依赖边界】只依赖 A 的公共契约（schemas/constants），不依赖 engine/B/C/database。
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from app.schemas import (
    MachineSchema,
    OrderSchema,
    ProcessStepSchema,
    ResourceSnapshotSchema,
    TaskSchema,
    TimeWindowSchema,
    WorkerSchema,
)

_EPS = 1e-6


def find_free_slot(
    earliest: float,
    duration: float,
    busy_intervals: list[tuple[float, float]],
    blocked_windows: list[TimeWindowSchema] | None = None,
) -> float:
    """左移插空扫描器：在避开已排任务占用与故障/维护窗的前提下，找最早可连续加工起点。

    【算法】把"已排占用区间"与"停机窗"合并成禁排列表并按起点升序排列；从理论最早起点
    candidate 出发逐段碰撞检测，若 [candidate, candidate+duration] 能完整塞进下一个禁排区间
    左侧空隙则立即返回（紧致左移），否则把 candidate 推迟到该禁排区间结束再继续试探。

    :param earliest: 前序/物料/释放约束给出的理论最早开工时刻。
    :param duration: 本次任务总占用时长（setup_time + processing_time）。
    :param busy_intervals: 该设备（或工人）已排的 (start, end) 占用区间。
    :param blocked_windows: 设备不可用时间窗（故障 DOWN / 计划维护）。
    :return: 找到的最早可行起点。
    """
    forbidden = list(busy_intervals)
    if blocked_windows:
        for w in blocked_windows:
            forbidden.append((w.start_time, w.end_time))
    forbidden.sort(key=lambda item: (item[0], item[1]))

    candidate = earliest
    for b_start, b_end in forbidden:
        if candidate + duration <= b_start + _EPS:
            break
        if candidate < b_end - _EPS:
            candidate = b_end
    return round(candidate, 3)


def find_material_ready_time(
    earliest: float,
    requirements: list[tuple[str, float]],
    material_events: dict[str, list[tuple[float, float]]],
    base_stocks: dict[str, float],
) -> float:
    """物料全程齐套时间查找器（防"只看瞬时库存、忽略未来已被预定"导致穿仓）。

    【高频坑】不能只查 t 时刻瞬时余额：已排任务可能已把未来库存预定一空。本函数对每种物料
    逐个检验候选开工时刻 t：既要求 t 时刻余额 >= 需求，还要模拟推演 t 之后所有已排流水
    全程不低于需求；多种物料取齐套时刻最大值。

    :param requirements: [(material_id, need_qty)] 本工序物料总需求。
    :param material_events: 每种物料的 (时刻, 增减量) 事件账本（到货为正、占用为负）。
    :param base_stocks: 各物料 t=0 期初库存。
    :return: 所有物料齐套的最早时刻。
    """
    ready = earliest
    for mat_id, need_qty in requirements:
        if need_qty <= 0:
            continue
        events = sorted(material_events.get(mat_id, []), key=lambda x: x[0])
        candidate_times = sorted({ready, *[t for t, delta in events if t >= ready and delta > 0]})
        chosen = ready
        for t in candidate_times:
            bal = base_stocks.get(mat_id, 0.0)
            for ev_t, ev_d in events:
                if ev_t <= t + _EPS:
                    bal += ev_d
            if bal < need_qty - 1e-6:
                continue
            ok = True
            running = bal
            for ev_t, ev_d in events:
                if ev_t > t + _EPS:
                    running += ev_d
                    if running < need_qty - 1e-6:
                        ok = False
                        break
            if ok:
                chosen = t
                break
        else:
            chosen = candidate_times[-1] if candidate_times else ready
        ready = max(ready, chosen)
    return round(ready, 3)


def compute_setup_time(
    prev_product: str | None,
    curr_product: str,
    setup_map: dict[tuple[str, str], float],
    default: float = 12.0,
) -> float:
    """查序列相关换型矩阵：首单上机或与上批同型号时换型为 0，否则查表（缺省 12 分钟）。"""
    if prev_product is None or prev_product == curr_product:
        return 0.0
    return setup_map.get((prev_product, curr_product), default)


def decode_sequence(
    ordered_orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    fixed_tasks: list[TaskSchema] | None = None,
    remaining_override: list[TaskSchema] | None = None,
    prefer_min_setup: bool = True,
    setup_weight: float = 1.0,
    load_weight: float = 0.25,
    material_adjustments: dict[str, list[tuple[float, float]]] | None = None,
) -> list[TaskSchema]:
    """核心排程解码器：把订单优先级序列展开为满足全部硬约束的任务表。

    【双模式】
    - ``prefer_min_setup=False``：FIFO 机械顺排，严格按传入顺序把每个订单从头到尾排完；
    - ``prefer_min_setup=True``：智能合批模式，每波动态挑"就绪可排工序"中综合分最优者，
      对同产品连续排产给予奖励以减少换型，是启发式与 GA 解码的共同内核。

    :param ordered_orders: 按某启发式/遗传编码排好序的订单队列。
    :param resources: 全厂资源快照（设备/人员/工艺/换型矩阵/物料）。
    :param fixed_tasks: 重调度时必须原封不动锁定的已完工/在制任务（对应 C07/C08）。
    :param remaining_override: 因故障被打断后携带剩余加工工时的任务（沿用原 task_id）。
    :param prefer_min_setup: 是否启用智能合批与换型优化。
    :param setup_weight: 换型代价在选机评分中的权重。
    :param load_weight: 设备负载均衡在选机评分中的权重。
    :param material_adjustments: 可选物料事件时刻调整账本 ``{material_id: [(t, delta)]}``，用于多轮物料短缺重排。
    :return: 全部工序任务列表（按排程顺序）。
    """
    setup_map = {(r.from_product, r.to_product): r.setup_time for r in resources.changeover_rules}
    route_map: dict[str, list[ProcessStepSchema]] = defaultdict(list)
    for step in resources.process_routes:
        route_map[step.product_type].append(step)
    for ptype in route_map:
        route_map[ptype].sort(key=lambda s: s.sequence_no)

    machine_map = {m.machine_id: m for m in resources.machines}
    machine_busy: dict[str, list[tuple[float, float]]] = defaultdict(list)
    machine_history: dict[str, list[tuple[float, str]]] = defaultdict(list)
    worker_busy: dict[str, list[tuple[float, float]]] = defaultdict(list)

    # 物料动态账本：t=0 期初 + 在途补货 + 事件时刻短缺调整（正负事件用于全程齐套推演）
    base_stocks = {m.material_id: m.stock_quantity for m in resources.materials}
    mat_events: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for m in resources.materials:
        for arr in m.replenishments:
            mat_events[m.material_id].append((arr.arrival_time, arr.quantity))
        for adj_t, adj_d in (material_adjustments or {}).get(m.material_id, []):
            mat_events[m.material_id].append((adj_t, adj_d))

    order_map = {o.order_id: o for o in ordered_orders}
    scheduled: list[TaskSchema] = []
    order_prev_end: dict[tuple[str, int], float] = {}
    fixed_keys: set[tuple[str, int]] = set()

    # 步骤 1：先把锁定任务原封不动登记，占住对应设备/人员/物料预算。
    for ft in fixed_tasks or []:
        scheduled.append(ft.model_copy(deep=True))
        fixed_keys.add((ft.order_id, ft.sequence_no))
        if ft.end_time is not None:
            order_prev_end[(ft.order_id, ft.sequence_no)] = ft.end_time
        if ft.machine_id and ft.start_time is not None and ft.end_time is not None:
            machine_busy[ft.machine_id].append((ft.start_time, ft.end_time))
            machine_history[ft.machine_id].append((ft.end_time, ft.product_type))
        if ft.start_time is not None and ft.end_time is not None:
            for wid in ft.worker_ids:
                worker_busy[wid].append((ft.start_time, ft.end_time))
        step = next((s for s in route_map.get(ft.product_type, []) if s.sequence_no == ft.sequence_no), None)
        o_obj = order_map.get(ft.order_id)
        if step is not None and o_obj is not None and ft.start_time is not None:
            for req in step.material_requirements:
                mat_events[req.material_id].append((ft.start_time, -(req.quantity_per_unit * o_obj.quantity)))

    # 步骤 2：故障打断任务的剩余工时覆盖表（保留原 task_id 与剩余 processing_time）。
    override_map: dict[tuple[str, int], TaskSchema] = {}
    for rt in remaining_override or []:
        override_map[(rt.order_id, rt.sequence_no)] = rt

    # 步骤 3：分流两种展开策略（共用同一个强约束核 _place_single_task，保证对比公平）。
    if prefer_min_setup:
        order_next_seq: dict[str, int] = {}
        for o in ordered_orders:
            steps = route_map.get(o.product_type, [])
            next_s = next((s.sequence_no for s in steps if (o.order_id, s.sequence_no) not in fixed_keys), None)
            if next_s is not None:
                order_next_seq[o.order_id] = next_s
        order_rank = {o.order_id: idx for idx, o in enumerate(ordered_orders)}
        last_global_product: str | None = None
        task_counter = len(scheduled) + 1

        while order_next_seq:
            ready_candidates: list[tuple[float, OrderSchema, ProcessStepSchema]] = []
            for o_id, seq in order_next_seq.items():
                o = order_map[o_id]
                step = next(s for s in route_map[o.product_type] if s.sequence_no == seq)
                est_prev = order_prev_end.get((o_id, seq - 1), o.release_time)
                earliest = max(resources.current_time, o.release_time, est_prev)
                rank_bias = order_rank[o_id] * 4.0
                same_prod_bonus = -10.0 if last_global_product == o.product_type else 0.0
                ready_candidates.append((earliest + rank_bias + same_prod_bonus, o, step))
            ready_candidates.sort(key=lambda x: x[0])
            _, chosen_order, chosen_step = ready_candidates[0]
            last_global_product = chosen_order.product_type

            task = _place_single_task(
                chosen_order, chosen_step,
                override_map.get((chosen_order.order_id, chosen_step.sequence_no)),
                task_counter, resources, machine_map, machine_busy, machine_history,
                worker_busy, base_stocks, mat_events, setup_map, order_prev_end,
                prefer_min_setup=True, setup_weight=setup_weight, load_weight=load_weight,
            )
            scheduled.append(task)
            task_counter += 1
            order_prev_end[(chosen_order.order_id, chosen_step.sequence_no)] = task.end_time or 0.0
            steps = route_map[chosen_order.product_type]
            next_s = next(
                (s.sequence_no for s in steps
                 if s.sequence_no > chosen_step.sequence_no and (chosen_order.order_id, s.sequence_no) not in fixed_keys),
                None,
            )
            if next_s is None:
                order_next_seq.pop(chosen_order.order_id, None)
            else:
                order_next_seq[chosen_order.order_id] = next_s
    else:
        pending_items: list[tuple[OrderSchema, ProcessStepSchema]] = []
        for o in ordered_orders:
            for step in route_map.get(o.product_type, []):
                if (o.order_id, step.sequence_no) in fixed_keys:
                    continue
                pending_items.append((o, step))
        task_counter = len(scheduled) + 1
        for o, step in pending_items:
            task = _place_single_task(
                o, step, override_map.get((o.order_id, step.sequence_no)),
                task_counter, resources, machine_map, machine_busy, machine_history,
                worker_busy, base_stocks, mat_events, setup_map, order_prev_end,
                prefer_min_setup=False, setup_weight=0.0, load_weight=0.0,
            )
            scheduled.append(task)
            task_counter += 1
            order_prev_end[(o.order_id, step.sequence_no)] = task.end_time or 0.0

    return scheduled


def _place_single_task(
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
    """单工序排程决策核心：选机台、派工人、定时点三合一（合同网单次中标的等价物）。

    【设备与人员协同选优】遍历"每个兼容设备 × 每名持证工人"的组合，对每组独立计算：
    物料齐套时刻 -> 机台左移插空起点 -> 工人左移插空起点，取三者最大值作为该组合的真实开工时刻；
    再按评价函数（早完工 + 少换模 + 均衡负载）打分，选全局最优组合。这样保证不会因固定
    取前几名工人而错失更早开工的组合，最大化产线并行度与按期交付率。
    """
    requirements = [(req.material_id, req.quantity_per_unit * order.quantity) for req in step.material_requirements]
    earliest_base = max(
        resources.current_time,
        order.release_time,
        order_prev_end.get((order.order_id, step.sequence_no - 1), 0.0),
    )

    best_choice: tuple[float, MachineSchema, list[str], float, float, float, float] | None = None
    compatible = [m for m in resources.machines if step.process_id in m.process_ids]
    if not compatible:
        # 兜底：无兼容设备时取全部设备，保证解码不中断（校验阶段会报 C04 违约）。
        compatible = list(resources.machines)

    skill_workers = [w for w in resources.workers if step.required_skill in w.skill_types]
    if not skill_workers:
        skill_workers = list(resources.workers)
    need_workers = max(1, step.required_workers)

    for m in compatible:
        unit = m.processing_times.get(step.process_id, 2.5)
        proc_time = override_task.processing_time if override_task is not None else round(unit * order.quantity, 2)
        hist = machine_history.get(m.machine_id, [])
        prev_product = hist[-1][1] if hist else None
        setup = compute_setup_time(prev_product, order.product_type, setup_map)
        total = setup + proc_time

        # 物料齐套时刻只依赖订单与账本，与具体机台无关，先算一次。
        mat_ready = find_material_ready_time(earliest_base, requirements, mat_events, base_stocks)
        # 枚举持证工人组合（按空闲时刻排序，取前若干名即可覆盖最优解）。
        ranked_workers = sorted(skill_workers, key=lambda w: find_free_slot(mat_ready, total, worker_busy[w.worker_id]))
        m_load = sum(e - s for s, e in machine_busy[m.machine_id])

        for w in ranked_workers[: max(need_workers, 2)]:
            # 双向迭代收敛：确保机台空闲窗（避开故障）与工人空闲窗在同一连续起点完全对齐
            t_cand = mat_ready
            while True:
                machine_start = find_free_slot(t_cand, total, machine_busy[m.machine_id], m.unavailable_windows)
                worker_start = find_free_slot(machine_start, total, worker_busy[w.worker_id])
                if abs(worker_start - machine_start) < _EPS:
                    start = machine_start
                    break
                t_cand = max(machine_start, worker_start)
            end = round(start + total, 4)
            picked = [w.worker_id]
            # 多工人工序：补足其余持证工人，均从当前 worker_busy 账本插空。
            if need_workers > 1:
                for extra in ranked_workers:
                    if extra.worker_id in picked:
                        continue
                    picked.append(extra.worker_id)
                    if len(picked) >= need_workers:
                        break

            if not prefer_min_setup:
                score = start + 0.01 * compatible.index(m)
            else:
                score = start + setup_weight * setup + load_weight * m_load
            if best_choice is None or score < best_choice[0]:
                best_choice = (score, m, picked, setup, proc_time, start, end)

    assert best_choice is not None, f"未找到兼容设备: {order.order_id}-{step.process_id}"
    _, chosen_m, chosen_workers, setup_t, proc_t, s_time, e_time = best_choice

    # 把胜出的机台/工人/物料占用立即记入全局台账，保证后续任务不冲突。
    machine_busy[chosen_m.machine_id].append((s_time, e_time))
    machine_history[chosen_m.machine_id].append((e_time, order.product_type))
    for wid in chosen_workers:
        worker_busy[wid].append((s_time, e_time))
    for mat_id, need_qty in requirements:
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
        setup_time=round(setup_t, 4),
        processing_time=round(proc_t, 4),
        start_time=s_time,
        end_time=e_time,
    )
