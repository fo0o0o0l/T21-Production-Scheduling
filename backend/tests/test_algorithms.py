# -*- coding: utf-8 -*-
"""成员 D —— 调度算法模块单元测试（规范 §7.3 / §3.1）。

覆盖 run_fifo / run_heuristic / optimize / calculate_metrics 四个入口，并重点验证：
- GA 是真正的多代进化（锦标赛 + OX + 变异 + 精英保留），不是只解码一代；
- 合同网 candidate_bids 的投标得分真正参与机台选择；
- 同种子可复现、Pareto 前沿、统一口径 KPI 重算一致。

运行：cd backend && pytest tests/test_algorithms.py -q
"""

from __future__ import annotations

import random

from app.algorithms import calculate_metrics, optimize, run_fifo, run_heuristic
from app.algorithms import genetic as genetic_module
from app.core.constants import AlgorithmType
from app.schemas import (
    BidProposalSchema,
    MachineSchema,
    OrderSchema,
    ProcessStepSchema,
    ResourceSnapshotSchema,
    WorkerSchema,
)

FAST_GA = {"population_size": 12, "generations": 6}


def test_fifo_schedule(benchmark_case):
    """FIFO 基准：45 道工序全部排出、零违约、指标合法。"""
    r = run_fifo(benchmark_case.orders, benchmark_case.resources)
    assert r.algorithm == AlgorithmType.FIFO
    assert r.feasible and r.assert_passed
    assert len(r.violations) == 0
    assert len(r.tasks) == sum(
        1 for s in benchmark_case.resources.process_routes
        for o in benchmark_case.orders if s.product_type == o.product_type
    )
    assert 0.0 <= r.objective_values.on_time_delivery_rate <= 100.0
    assert r.objective_values.makespan > 0


def test_heuristic_schedule(benchmark_case):
    """启发式：零违约且综合分不低于 FIFO（换型/利用率优化生效）。"""
    f = run_fifo(benchmark_case.orders, benchmark_case.resources)
    h = run_heuristic(benchmark_case.orders, benchmark_case.resources)
    assert h.algorithm == AlgorithmType.HEURISTIC
    assert len(h.violations) == 0
    assert h.objective_values.weighted_score >= f.objective_values.weighted_score - 1e-6


def test_ga_optimize_with_pareto(benchmark_case):
    """GA + 合同网：零违约、产出 Pareto 前沿、综合分优于 FIFO。"""
    f = run_fifo(benchmark_case.orders, benchmark_case.resources)
    g = optimize(benchmark_case.orders, benchmark_case.resources, config={"seed": 42, **FAST_GA})
    assert g.algorithm == AlgorithmType.GA_CONTRACT_NET
    assert len(g.violations) == 0
    assert len(g.pareto_front) >= 1
    assert all(p.objectives.on_time_delivery_rate >= 0 for p in g.pareto_front)
    assert g.objective_values.weighted_score >= f.objective_values.weighted_score - 1e-6


def test_ga_is_multi_generation(monkeypatch, benchmark_case):
    """多代 GA：解码调用次数必须明显超过初始种群规模，证明发生选择/交叉/变异迭代。"""
    calls = {"count": 0}
    original = genetic_module.decode_sequence

    def counting_decode(*args, **kwargs):
        calls["count"] += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(genetic_module, "decode_sequence", counting_decode)
    genetic_module.solve(
        benchmark_case.orders,
        benchmark_case.resources,
        seed=7,
        population_size=6,
        generations=3,
    )
    assert calls["count"] > 6


def test_ox_crossover_preserves_permutation():
    """OX 顺序交叉：子代必须是父代基因的合法排列，不能重复或缺失。"""
    parent_a = list(range(10))
    parent_b = [9, 0, 8, 1, 7, 2, 6, 3, 5, 4]
    child = genetic_module._ox_crossover(parent_a, parent_b, random.Random(3))
    assert sorted(child) == list(range(10))


def _bid_resources() -> tuple[list[OrderSchema], ResourceSnapshotSchema]:
    """构造两台能力完全相同的机台，用于隔离验证投标得分对选机的影响。"""
    orders = [OrderSchema(
        order_id="O001", product_type="A", quantity=1, priority=1,
        release_time=0.0, due_time=100.0,
    )]
    resources = ResourceSnapshotSchema(
        current_time=0.0,
        machines=[
            MachineSchema(machine_id="M_A", machine_type="CNC", process_ids=["P001"],
                          processing_times={"P001": 1.0}),
            MachineSchema(machine_id="M_B", machine_type="CNC", process_ids=["P001"],
                          processing_times={"P001": 1.0}),
        ],
        process_routes=[ProcessStepSchema(
            process_id="P001", product_type="A", sequence_no=1, process_name="机加工",
            required_skill="SKILL_CNC", required_workers=1, material_requirements=[],
        )],
        workers=[WorkerSchema(worker_id="W001", worker_name="张工", skill_types=["SKILL_CNC"])],
    )
    return orders, resources


def test_candidate_bids_drive_machine_selection():
    """合同网投标：两台机台完全同质时，投标分更优（更低）的机台必须中标。"""
    orders, resources = _bid_resources()
    bids = {
        "O001-S1": [
            BidProposalSchema(
                device_agent_id="AGENT_DEVICE_M_A", machine_id="M_A", task_id="O001-S1",
                estimated_start_time=50.0, estimated_end_time=51.0, bid_score=100.0,
            ),
            BidProposalSchema(
                device_agent_id="AGENT_DEVICE_M_B", machine_id="M_B", task_id="O001-S1",
                estimated_start_time=1.0, estimated_end_time=2.0, bid_score=1.0,
            ),
        ]
    }
    result = optimize(
        orders, resources, candidate_bids=bids,
        config={"seed": 1, "population_size": 4, "generations": 2},
    )
    assert len(result.violations) == 0
    assert {t.machine_id for t in result.tasks} == {"M_B"}


def test_infeasible_bid_is_penalized():
    """合同网投标：不可行投标机台不得中标，即使其自身加工更快。"""
    orders, resources = _bid_resources()
    resources.machines[1].processing_times["P001"] = 0.1  # M_B 名义更快
    bids = {
        "O001-S1": [
            BidProposalSchema(
                device_agent_id="AGENT_DEVICE_M_A", machine_id="M_A", task_id="O001-S1",
                estimated_start_time=10.0, estimated_end_time=11.0, bid_score=10.0,
            ),
            BidProposalSchema(
                device_agent_id="AGENT_DEVICE_M_B", machine_id="M_B", task_id="O001-S1",
                estimated_start_time=1.0, estimated_end_time=2.0, bid_score=1.0, feasible=False,
            ),
        ]
    }
    result = optimize(
        orders, resources, candidate_bids=bids,
        config={"seed": 1, "population_size": 4, "generations": 2},
    )
    assert {t.machine_id for t in result.tasks} == {"M_A"}


def test_ga_reproducible(benchmark_case):
    """同种子可复现：两次 GA 运行得到相同任务数、指标与 Pareto 规模。"""
    a = optimize(benchmark_case.orders, benchmark_case.resources, config={"seed": 7, **FAST_GA})
    b = optimize(benchmark_case.orders, benchmark_case.resources, config={"seed": 7, **FAST_GA})
    assert len(a.tasks) == len(b.tasks)
    assert a.objective_values == b.objective_values
    assert len(a.pareto_front) == len(b.pareto_front)


def test_calculate_metrics_independent(benchmark_case):
    """calculate_metrics 独立重算 KPI，与方案自带指标一致（统一口径防作弊）。"""
    r = optimize(benchmark_case.orders, benchmark_case.resources, config=FAST_GA)
    recomputed = calculate_metrics(r, benchmark_case.orders, benchmark_case.resources)
    assert recomputed.on_time_delivery_rate == r.objective_values.on_time_delivery_rate
    assert recomputed.machine_utilization == r.objective_values.machine_utilization
    assert recomputed.makespan == r.objective_values.makespan
