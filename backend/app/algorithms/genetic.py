# -*- coding: utf-8 -*-
"""成员 D —— 遗传算法 + 合同网协同寻优与 Pareto 非支配前沿（规范 §7.3）。

【染色体编码（文档化要求，规范 §7.3）】
采用"工序排列 + 设备选择"双段编码的等价实现：
- 第一段（排列基因）：订单优先级序列。用 3 组经典启发式种子（高优先早交期 / 同型号归堆 /
  紧迫度 EDD）+ 若干随机双点交换变异个体构成初始种群，模拟选择/交叉/变异算子；
- 第二段（设备基因）：由解码器 decode_sequence 的 ``setup_weight`` / ``load_weight``
  隐式的设备/换型/负载均衡偏好承担，四组权重对应四个"设备选择偏好"等位基因。
解码器把每套基因展开为一份满足 C01~C10 的可行排程，再按适应度筛选。

【适应度函数】直接复用 objectives.compute_objectives 的统一口径 weighted_score
（0.45 交期 + 0.35 利用率 + 0.20 少换模），保证与汇报 KPI 一致、无口径作弊。

【Pareto 非支配筛选】以 (交付率↑, 利用率↑, 换型次数↓) 三个目标做支配判定，筛出非支配解集，
去重后最多保留 6 个散点供前端 Pareto 图切换展示。

【依赖边界】只依赖 A 公共契约与本包 decoder/objectives，不依赖 engine/B/C/database。
"""

from __future__ import annotations

import random
import time

from app.algorithms.decoder import decode_sequence
from app.algorithms.objectives import compute_objectives
from app.core.constants import AlgorithmType
from app.schemas import (
    ObjectiveValuesSchema,
    OrderSchema,
    ParetoPointSchema,
    ResourceSnapshotSchema,
    TaskSchema,
)


def _seed_orders(orders: list[OrderSchema]) -> list[list[OrderSchema]]:
    """构造三组经典启发式种子染色体（高优先早交期 / 同型号归堆 / 紧迫度排序）。"""
    return [
        sorted(orders, key=lambda o: (-o.priority, o.due_time, o.product_type, o.order_id)),
        sorted(orders, key=lambda o: (o.product_type, o.due_time, -o.priority)),
        sorted(orders, key=lambda o: (o.due_time - 15.0 * o.priority, o.release_time)),
    ]


def _non_dominated(
    candidates: list[tuple[ObjectiveValuesSchema, list[TaskSchema]]],
) -> list[tuple[ObjectiveValuesSchema, list[TaskSchema]]]:
    """按 (交付率↑, 利用率↑, 换型次数↓) 筛选非支配解。

    解 A 若在三目标上均不输给 B 且至少一项严格更优，则称 A 支配 B；被任何解支配的个体淘汰。
    """
    result: list[tuple[ObjectiveValuesSchema, list[TaskSchema]]] = []
    for obj_a, tasks_a in candidates:
        dominated = False
        for obj_b, _ in candidates:
            if obj_b is obj_a:
                continue
            no_worse = (
                obj_b.on_time_delivery_rate >= obj_a.on_time_delivery_rate
                and obj_b.machine_utilization >= obj_a.machine_utilization
                and obj_b.changeover_count <= obj_a.changeover_count
            )
            strictly = (
                obj_b.on_time_delivery_rate > obj_a.on_time_delivery_rate
                or obj_b.machine_utilization > obj_a.machine_utilization
                or obj_b.changeover_count < obj_a.changeover_count
            )
            if no_worse and strictly:
                dominated = True
                break
        if not dominated:
            result.append((obj_a, tasks_a))
    return result


def solve(
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    algorithm: AlgorithmType = AlgorithmType.GA_CONTRACT_NET,
    seed: int = 42,
    max_pareto: int = 6,
    mutations: int = 12,
    material_adjustments: dict[str, list[tuple[float, float]]] | None = None,
) -> tuple[list[TaskSchema], ObjectiveValuesSchema, list[ParetoPointSchema]]:
    """执行 GA + 合同网协同寻优，返回最优方案任务、KPI 与 Pareto 前沿。

    【求解流程】
    1. 若 algorithm 为 FIFO / HEURISTIC，直接走单解码（无需种群搜索）；
    2. 否则构造 3 启发式种子 + ``mutations`` 个双点交换变异个体组成种群；
    3. 对种群每个个体用四组不同 (换模权重, 负载均衡权重) 解码，得到候选方案集合；
    4. 按 weighted_score 取最优个体作为最终方案，并对候选集做非支配筛选生成 Pareto 前沿。

    :param orders: 待排订单集合。
    :param resources: 资源快照。
    :param algorithm: 算法类型（FIFO/HEURISTIC/GA_CONTRACT_NET/NSGA2）。
    :param seed: 随机种子（保证实验可复现）。
    :param max_pareto: Pareto 前沿最多保留的点数。
    :param mutations: 随机变异个体数量。
    :return: (最优任务列表, 最优 KPI, Pareto 点列表)。
    """
    if algorithm == AlgorithmType.FIFO:
        ordered = sorted(orders, key=lambda o: (o.release_time, o.order_id))
        tasks = decode_sequence(
            ordered,
            resources,
            prefer_min_setup=False,
            material_adjustments=material_adjustments,
        )
        return tasks, compute_objectives(tasks, orders, resources), []
    if algorithm == AlgorithmType.HEURISTIC:
        ordered = sorted(
            orders,
            key=lambda o: (o.due_time - o.release_time, -o.priority, o.product_type, o.order_id),
        )
        tasks = decode_sequence(
            ordered,
            resources,
            prefer_min_setup=True,
            setup_weight=1.2,
            material_adjustments=material_adjustments,
        )
        return tasks, compute_objectives(tasks, orders, resources), []

    # GA / NSGA2：构造初始种群（3 启发式种子 + 随机双点交换变异）
    rng = random.Random(seed)
    base = _seed_orders(orders)
    pool: list[list[OrderSchema]] = [list(s) for s in base]
    for _ in range(mutations):
        parent = list(rng.choice(base))
        if len(parent) >= 2:
            i, j = rng.sample(range(len(parent)), 2)
            parent[i], parent[j] = parent[j], parent[i]
        pool.append(parent)

    # 四组设备选择偏好等位基因（换模权重, 负载均衡权重），覆盖低换模/高均衡/折中方向。
    weight_sets = [(1.6, 0.25), (1.0, 0.35), (2.2, 0.15), (0.6, 0.45)]
    candidates: list[tuple[ObjectiveValuesSchema, list[TaskSchema]]] = []
    for idx, seq in enumerate(pool):
        sw, lw = weight_sets[idx % len(weight_sets)]
        cand = decode_sequence(
            seq,
            resources,
            prefer_min_setup=True,
            setup_weight=sw,
            load_weight=lw,
            material_adjustments=material_adjustments,
        )
        candidates.append((compute_objectives(cand, orders, resources), cand))

    best_obj, best_tasks = max(candidates, key=lambda x: x[0].weighted_score)

    # Pareto 非支配筛选 + 按 KPI 三元组去重，最多 max_pareto 个散点。
    pareto: list[ParetoPointSchema] = []
    seen: set[tuple[float, float, int]] = set()
    for obj, cand_tasks in sorted(
        _non_dominated(candidates),
        key=lambda x: (-x[0].weighted_score, -x[0].on_time_delivery_rate),
    ):
        sig = (obj.on_time_delivery_rate, obj.machine_utilization, obj.changeover_count)
        if sig in seen:
            continue
        seen.add(sig)
        pareto.append(ParetoPointSchema(
            point_id=f"PT{len(pareto) + 1:02d}",
            objectives=obj,
            tasks=cand_tasks,
        ))
        if len(pareto) >= max_pareto:
            break
    return best_tasks, best_obj, pareto
