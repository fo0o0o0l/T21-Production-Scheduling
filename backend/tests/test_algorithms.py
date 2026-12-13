# -*- coding: utf-8 -*-
"""成员 D —— 调度算法模块单元测试（规范 §7.3 / §3.1）。

覆盖 run_fifo / run_heuristic / optimize / calculate_metrics 四个入口，
验证：合法可行（0 违约）、任务数正确、KPI 在合法区间、GA 产出 Pareto 前沿、同种子可复现。

运行：cd backend && pytest tests/test_algorithms.py -q
"""

from __future__ import annotations

from app.algorithms import calculate_metrics, optimize, run_fifo, run_heuristic
from app.core.constants import AlgorithmType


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
    g = optimize(benchmark_case.orders, benchmark_case.resources, config={"seed": 42})
    assert g.algorithm == AlgorithmType.GA_CONTRACT_NET
    assert len(g.violations) == 0
    assert len(g.pareto_front) >= 1
    assert all(p.objectives.on_time_delivery_rate >= 0 for p in g.pareto_front)
    assert g.objective_values.weighted_score >= f.objective_values.weighted_score - 1e-6


def test_ga_reproducible(benchmark_case):
    """同种子可复现：两次 GA 运行得到相同任务数、指标与 Pareto 规模。"""
    a = optimize(benchmark_case.orders, benchmark_case.resources, config={"seed": 7})
    b = optimize(benchmark_case.orders, benchmark_case.resources, config={"seed": 7})
    assert len(a.tasks) == len(b.tasks)
    assert a.objective_values == b.objective_values
    assert len(a.pareto_front) == len(b.pareto_front)


def test_calculate_metrics_independent(benchmark_case):
    """calculate_metrics 独立重算 KPI，与方案自带指标一致（统一口径防作弊）。"""
    r = optimize(benchmark_case.orders, benchmark_case.resources)
    recomputed = calculate_metrics(r, benchmark_case.orders, benchmark_case.resources)
    assert recomputed.on_time_delivery_rate == r.objective_values.on_time_delivery_rate
    assert recomputed.machine_utilization == r.objective_values.machine_utilization
    assert recomputed.makespan == r.objective_values.makespan
