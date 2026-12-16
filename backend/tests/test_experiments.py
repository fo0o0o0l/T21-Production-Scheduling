# -*- coding: utf-8 -*-
"""成员 D —— 批量对照实验模块单元测试（规范 §7.3 / §3.1）。

覆盖 run_batch：多场景对照记录数量、FIFO/GA 成对出现、相对 FIFO 提升指标、
零违约与断言通过、同种子可复现。

运行：cd backend && pytest tests/test_experiments.py -q
"""

from __future__ import annotations

from app.core.constants import AlgorithmType
from app.experiments import DEFAULT_SCENARIOS, run_batch


def test_batch_produces_paired_records(benchmark_case):
    """每组场景产出 FIFO + GA 两条记录，且全部零违约、断言通过。"""
    records = run_batch(benchmark_case.orders, benchmark_case.resources, seed=42)
    assert len(records) == len(DEFAULT_SCENARIOS) * 2
    by_exp: dict[str, list] = {}
    for r in records:
        by_exp.setdefault(r.experiment_id, []).append(r)
    for exp_id, pair in by_exp.items():
        algos = {r.algorithm for r in pair}
        assert AlgorithmType.FIFO in algos and AlgorithmType.GA_CONTRACT_NET in algos
        assert all(r.constraint_violations == 0 and r.assert_passed for r in pair)


def test_batch_relative_metrics(benchmark_case):
    """GA 记录含相对 FIFO 的提升指标（相对% 与百分点差）。"""
    records = run_batch(benchmark_case.orders, benchmark_case.resources, seed=42,
                        scenarios=[("EXP001", "baseline", 0)])
    ga = next(r for r in records if r.algorithm == AlgorithmType.GA_CONTRACT_NET)
    fifo = next(r for r in records if r.algorithm == AlgorithmType.FIFO)
    assert ga.on_time_pp_vs_fifo is not None
    assert ga.on_time_pp_vs_fifo == round(ga.on_time_rate - fifo.on_time_rate, 2)
    assert 0.0 <= ga.on_time_rate <= 100.0


def test_batch_reproducible(benchmark_case):
    """同种子批量实验的确定性字段完全一致（reschedule_seconds 为墙钟耗时，天然不可复现，排除）。"""
    a = run_batch(benchmark_case.orders, benchmark_case.resources, seed=42)
    b = run_batch(benchmark_case.orders, benchmark_case.resources, seed=42)
    keys = ["experiment_id", "algorithm", "seed", "on_time_rate", "machine_utilization",
            "changeover_count", "makespan", "on_time_pp_vs_fifo"]
    assert [tuple(getattr(r, k) for k in keys) for r in a] == [
        tuple(getattr(r, k) for k in keys) for r in b
    ]
