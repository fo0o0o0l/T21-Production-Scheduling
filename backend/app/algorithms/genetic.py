# -*- coding: utf-8 -*-
"""成员 D —— 多代遗传算法 + 合同网协同寻优与 Pareto 非支配前沿（规范 §7.3）。

【染色体编码（双段编码）】
- 第一段（工序排列基因）：订单全排列 ``perm``，决定解码器的派工优先序与合批倾向；
- 第二段（设备选择基因）：``setup_gene`` / ``load_gene`` 两个 [0,1] 实数基因，分别映射为
  换型代价权重与设备负载均衡权重，决定解码器在同一工序的兼容机台之间如何取舍。
解码器把每条染色体展开为一份满足 C01~C10 的可行排程，再交给适应度函数评价。

【遗传算子（真正的多代进化，替换"只解码一代"的实现）】
1. 初始种群：EDD / 优先级+交期 / 同型号归堆 / 短单优先 / FIFO / 松弛度最小 六类启发式种子
   + 随机排列补足种群规模；
2. 选择：锦标赛选择（tournament size=3）；
3. 交叉：OX 顺序交叉（Order Crossover），保证子代仍是合法排列；设备基因采用算术混合；
4. 变异：交换变异 / 插入变异 / 片段逆序 + 设备基因高斯扰动；
5. 精英保留：每代最优 ``elite_size`` 个个体直接进入下一代，保证适应度不退化。

【适应度函数】直接复用 objectives.compute_objectives 的统一口径 weighted_score
（默认 0.60 交期 + 0.25 利用率 + 0.15 少换模），按期交付率为第一主目标。

【合同网协同】``candidate_bids`` 按 (order_id, sequence_no) 对齐传入解码器，设备投标得分
相对同工序最优标书归一化后参与选机打分，使 GA 真正利用合同网协商信息。

【Pareto 非支配筛选】以 (交付率↑, 利用率↑, 换型次数↓) 三个目标做支配判定，筛出非支配解集，
去重后最多保留 ``max_pareto`` 个散点供前端 Pareto 图切换展示。

【依赖边界】只依赖 A 公共契约与本包 decoder/objectives，不依赖 engine/B/C/database。
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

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


@dataclass
class _Individual:
    """一条 GA 染色体及其解码结果（排列 + 设备选择权重基因）。"""

    perm: list[int]
    setup_gene: float = 0.5
    load_gene: float = 0.5
    tasks: list[TaskSchema] | None = None
    objective: ObjectiveValuesSchema | None = None


def _score_key(ind: _Individual) -> tuple[float, float, float, int]:
    """适应度排序键：综合加权分优先，其后依次用交付率、利用率、换型次数打破平局。"""
    obj = ind.objective
    assert obj is not None, "个体尚未评价"
    return (
        obj.weighted_score,
        obj.on_time_delivery_rate,
        obj.machine_utilization,
        -obj.changeover_count,
    )


def _seed_permutations(orders: list[OrderSchema], resources: ResourceSnapshotSchema) -> list[list[int]]:
    """构造六类经典启发式种子排列（去重后返回）。"""
    n = len(orders)
    indices = list(range(n))

    unit_sum = {}
    for o in orders:
        steps = [s for s in resources.process_routes if s.product_type == o.product_type]
        total = 0.0
        for step in steps:
            compatible = [m for m in resources.machines if step.process_id in m.process_ids]
            unit = min((m.processing_times.get(step.process_id, 2.5) for m in compatible), default=2.5)
            total += unit * o.quantity
        unit_sum[o.order_id] = total

    keys = [
        lambda i: (orders[i].due_time, orders[i].order_id),
        lambda i: (-orders[i].priority, orders[i].due_time, orders[i].order_id),
        lambda i: (orders[i].product_type, orders[i].due_time, orders[i].order_id),
        lambda i: (unit_sum[orders[i].order_id], orders[i].due_time, orders[i].order_id),
        lambda i: (orders[i].release_time, orders[i].order_id),
        lambda i: (orders[i].due_time - unit_sum[orders[i].order_id], orders[i].due_time),
    ]
    seeds: list[list[int]] = []
    for key in keys:
        perm = sorted(indices, key=key)
        if perm not in seeds:
            seeds.append(perm)
    return seeds


def _ox_crossover(parent_a: list[int], parent_b: list[int], rng: random.Random) -> list[int]:
    """OX 顺序交叉：保留父代 A 的一段连续基因，其余位置按父代 B 的相对顺序填充。"""
    n = len(parent_a)
    if n < 2:
        return parent_a[:]
    left, right = sorted(rng.sample(range(n), 2))
    child: list[int | None] = [None] * n
    child[left:right + 1] = parent_a[left:right + 1]
    used = {g for g in child if g is not None}
    fill_values = [g for g in parent_b if g not in used]
    cursor = 0
    for idx in range(n):
        if child[idx] is None:
            child[idx] = fill_values[cursor]
            cursor += 1
    return [int(g) for g in child]


def _mutate_permutation(perm: list[int], rng: random.Random, rate: float) -> list[int]:
    """排列变异：交换 / 插入 / 片段逆序三种算子按概率随机触发。"""
    result = perm[:]
    n = len(result)
    if n < 2:
        return result
    if rng.random() < rate:
        i, j = rng.sample(range(n), 2)
        if rng.random() < 0.5:
            result[i], result[j] = result[j], result[i]
        else:
            gene = result.pop(i)
            result.insert(j, gene)
    if rng.random() < rate * 0.5:
        i, j = sorted(rng.sample(range(n), 2))
        result[i:j + 1] = reversed(result[i:j + 1])
    return result


def _blend_gene(gene_a: float, gene_b: float, rng: random.Random, mutation_rate: float) -> float:
    """设备选择基因的算术交叉 + 高斯变异，并裁剪回 [0,1]。"""
    alpha = rng.random()
    value = alpha * gene_a + (1.0 - alpha) * gene_b
    if rng.random() < mutation_rate:
        value += rng.gauss(0.0, 0.12)
    return min(1.0, max(0.0, value))


def _tournament(population: list[_Individual], rng: random.Random, size: int = 3) -> _Individual:
    """锦标赛选择：随机抽 size 个个体，取适应度最高者。"""
    contenders = [population[rng.randrange(len(population))] for _ in range(min(size, len(population)))]
    return max(contenders, key=_score_key)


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
    material_adjustments: dict[str, list[tuple[float, float]]] | None = None,
    candidate_bids: dict[str, list[Any]] | None = None,
    population_size: int = 24,
    generations: int = 18,
    crossover_rate: float = 0.9,
    mutation_rate: float = 0.3,
    elite_size: int = 3,
    local_search_rounds: int = 0,
) -> tuple[list[TaskSchema], ObjectiveValuesSchema, list[ParetoPointSchema]]:
    """执行多代 GA + 合同网协同寻优，返回最优方案任务、KPI 与 Pareto 前沿。

    【求解流程】
    1. 若 algorithm 为 FIFO / HEURISTIC，直接走单次解码（无需种群搜索）；
    2. 否则构造启发式种子 + 随机个体组成初始种群；
    3. 逐代执行锦标赛选择、OX 交叉、变异与精英保留，每代全部个体经解码器展开为可行排程；
    4. 以统一口径 weighted_score 选最优个体，并对历史评价过的全部个体做非支配筛选生成 Pareto 前沿。

    :param orders: 待排订单集合。
    :param resources: 资源快照。
    :param algorithm: 算法类型（FIFO/HEURISTIC/GA_CONTRACT_NET/NSGA2）。
    :param seed: 随机种子（保证实验可复现）。
    :param max_pareto: Pareto 前沿最多保留的点数。
    :param material_adjustments: 物料事件调整账本。
    :param candidate_bids: 合同网候选投标（按 task_id 归集，内部按订单+工序号对齐）。
    :param population_size: 种群规模。
    :param generations: 进化代数（必须 >= 2 才是真正的多代 GA）。
    :param crossover_rate: OX 交叉概率。
    :param mutation_rate: 排列/设备基因变异概率。
    :param elite_size: 每代精英保留个数。
    :param local_search_rounds: 精英局部强化轮数（0 表示关闭；批量实验建议 2）。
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
            candidate_bids=candidate_bids,
        )
        return tasks, compute_objectives(tasks, orders, resources), []

    if not orders:
        return [], compute_objectives([], orders, resources), []

    rng = random.Random(seed)
    n = len(orders)
    population_size = max(2, population_size)
    generations = max(2, generations)
    elite_size = max(1, min(elite_size, population_size - 1))

    # 评价缓存：同一排列 + 同一设备基因只解码一次，既提速又保证可复现。
    cache: dict[tuple[tuple[int, ...], float, float], tuple[list[TaskSchema], ObjectiveValuesSchema]] = {}
    archive: dict[tuple[tuple[int, ...], float, float], _Individual] = {}

    def evaluate(ind: _Individual) -> None:
        key = (tuple(ind.perm), round(ind.setup_gene, 4), round(ind.load_gene, 4))
        cached = cache.get(key)
        if cached is not None:
            ind.tasks, ind.objective = cached
            archive[key] = ind
            return
        setup_weight = 0.2 + 3.0 * ind.setup_gene
        load_weight = 0.02 + 0.12 * ind.load_gene
        tasks = decode_sequence(
            [orders[i] for i in ind.perm],
            resources,
            prefer_min_setup=True,
            setup_weight=setup_weight,
            load_weight=load_weight,
            material_adjustments=material_adjustments,
            candidate_bids=candidate_bids,
            bid_weight=0.5,
        )
        obj = compute_objectives(tasks, orders, resources)
        cache[key] = (tasks, obj)
        archive[key] = ind
        ind.tasks, ind.objective = tasks, obj

    # 步骤 1：初始种群（启发式种子 + 随机排列 + 设备权重基因网格）。
    population: list[_Individual] = []
    seeds = _seed_permutations(orders, resources)
    gene_grid = [(0.25, 0.2), (0.5, 0.5), (0.75, 0.35), (0.9, 0.8), (0.15, 0.6), (0.6, 0.1)]
    for idx in range(population_size):
        if idx < len(seeds):
            perm = seeds[idx][:]
        else:
            perm = list(range(n))
            rng.shuffle(perm)
        setup_gene, load_gene = gene_grid[idx % len(gene_grid)]
        if idx >= len(gene_grid):
            setup_gene = rng.random()
            load_gene = rng.random()
        population.append(_Individual(perm=perm, setup_gene=setup_gene, load_gene=load_gene))

    # 步骤 2：逐代进化。每一代都对全部个体解码，archive 保留全部历史评价解供 Pareto 筛选。
    for ind in population:
        evaluate(ind)

    for _generation in range(generations):
        population.sort(key=_score_key, reverse=True)
        next_population = [
            _Individual(
                perm=ind.perm[:],
                setup_gene=ind.setup_gene,
                load_gene=ind.load_gene,
                tasks=ind.tasks,
                objective=ind.objective,
            )
            for ind in population[:elite_size]
        ]
        while len(next_population) < population_size:
            parent_a = _tournament(population, rng)
            parent_b = _tournament(population, rng)
            if rng.random() < crossover_rate:
                child_perm = _ox_crossover(parent_a.perm, parent_b.perm, rng)
            else:
                child_perm = parent_a.perm[:]
            child = _Individual(
                perm=_mutate_permutation(child_perm, rng, mutation_rate),
                setup_gene=_blend_gene(parent_a.setup_gene, parent_b.setup_gene, rng, mutation_rate),
                load_gene=_blend_gene(parent_a.load_gene, parent_b.load_gene, rng, mutation_rate),
            )
            evaluate(child)
            next_population.append(child)
        population = next_population

    # 步骤 3：精英局部强化（memetic）：对历史最优排列做交换/插入邻域爬山，
    # 再复评一组设备选择基因，弥补多代 GA 的随机搜索在个别场景下的不稳定性。
    def hill_climb(start: _Individual) -> _Individual:
        evaluate(start)
        current = start
        for _ in range(max(0, local_search_rounds)):
            best = current
            # 交换邻域
            for i in range(n):
                for j in range(i + 1, n):
                    perm = current.perm[:]
                    perm[i], perm[j] = perm[j], perm[i]
                    cand = _Individual(perm, current.setup_gene, current.load_gene)
                    evaluate(cand)
                    if _score_key(cand) > _score_key(best):
                        best = cand
            # 插入邻域
            for i in range(n):
                for j in range(n):
                    if i == j:
                        continue
                    perm = current.perm[:]
                    gene = perm.pop(i)
                    perm.insert(j, gene)
                    cand = _Individual(perm, current.setup_gene, current.load_gene)
                    evaluate(cand)
                    if _score_key(cand) > _score_key(best):
                        best = cand
            if _score_key(best) <= _score_key(current):
                break
            current = best
        # 设备选择基因网格复评
        elite = current
        for setup_gene, load_gene in gene_grid:
            cand = _Individual(current.perm[:], setup_gene, load_gene)
            evaluate(cand)
            if _score_key(cand) > _score_key(elite):
                elite = cand
        return elite

    top_individuals = sorted(archive.values(), key=_score_key, reverse=True)[:4]
    for individual in top_individuals:
        hill_climb(individual)

    # 从全部历史评价解中选出最优个体；精英保留保证其不劣于初始 FIFO/EDD 种子。
    ranked = sorted(
        (
            (ind.objective, ind.tasks)
            for ind in archive.values()
            if ind.objective is not None and ind.tasks is not None
        ),
        key=lambda item: (
            item[0].weighted_score,
            item[0].on_time_delivery_rate,
            item[0].machine_utilization,
            -item[0].changeover_count,
        ),
        reverse=True,
    )
    best_obj, best_tasks = ranked[0]

    # 步骤 4：Pareto 非支配筛选 + 按 KPI 三元组去重，最多 max_pareto 个散点。
    pareto: list[ParetoPointSchema] = []
    seen: set[tuple[float, float, int]] = set()
    for obj, cand_tasks in sorted(
        _non_dominated(ranked),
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
