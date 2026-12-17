# -*- coding: utf-8 -*-
"""成员 D —— 多目标评价 KPI 计算（统一"防作弊全订单分母"口径，规范 §1.3）。

【模块定位】
按全组约定口径计算按期交付率、设备利用率、换型次数、Makespan 与综合加权得分。
"防作弊"核心：按期交付率的分母是全部订单数，绝不剔除未排完或逾期订单，
杜绝通过"丢弃难单"刷高指标。所有算法、重调度、Pareto、对照实验共用本口径。

【依赖边界】只依赖 A 公共契约（schemas）。
"""

from __future__ import annotations

from collections import defaultdict

from app.schemas import (
    ObjectiveValuesSchema,
    OrderSchema,
    ResourceSnapshotSchema,
    TaskSchema,
)


def compute_objectives(
    tasks: list[TaskSchema],
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    w_delivery: float = 0.60,
    w_util: float = 0.25,
    w_setup: float = 0.15,
) -> ObjectiveValuesSchema:
    """按统一口径计算多目标 KPI。

    【指标公式】
    1. on_time_delivery_rate = 全部工序排完且末道工序 end_time <= due_time 的订单数 / 总订单数 × 100；
    2. makespan = max(end_time)；
    3. machine_utilization = sum(processing_time) / (设备数 × makespan) × 100（净加工，不含换模）；
    4. changeover_count / total_setup_time = setup_time>0 的任务数与换型耗时总和；
    5. weighted_score = w_delivery×交付率 + w_util×利用率 + w_setup×(1 - 换模/加工比)；
       默认权重 0.60/0.25/0.15，明确把按期交付率作为第一主目标，利用率次之，换型最少化为辅助目标。

    :param tasks: 排程任务列表。
    :param orders: 订单集合。
    :param resources: 资源快照（提供设备数、工艺路线工序数）。
    :param w_delivery: 交付率权重。
    :param w_util: 利用率权重。
    :param w_setup: 少换模权重。
    :return: 统一 KPI 对象 ObjectiveValuesSchema。
    """
    order_end: dict[str, float] = {}
    order_task_cnt: dict[str, int] = defaultdict(int)
    for t in tasks:
        order_task_cnt[t.order_id] += 1
        if t.end_time is not None:
            order_end[t.order_id] = max(order_end.get(t.order_id, 0.0), t.end_time)

    route_counts: dict[str, int] = defaultdict(int)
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
    avail_total = max(makespan * machine_count, 1.0)
    utilization = round(min(100.0, total_proc / avail_total * 100.0), 2)

    norm_setup_penalty = min(1.0, total_setup / max(total_proc, 1.0))
    weighted = round(
        w_delivery * (on_time_rate / 100.0)
        + w_util * (utilization / 100.0)
        + w_setup * (1.0 - norm_setup_penalty),
        4,
    )
    return ObjectiveValuesSchema(
        on_time_delivery_rate=on_time_rate,
        machine_utilization=utilization,
        changeover_count=changeover_count,
        total_setup_time=total_setup,
        makespan=makespan,
        weighted_score=weighted,
    )
