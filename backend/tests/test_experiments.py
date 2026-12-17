# -*- coding: utf-8 -*-
"""成员 D —— 批量对照实验模块单元测试（规范 §7.3 / §13）。

覆盖 run_batch：24 组实验矩阵、FIFO/GA 成对出现、相对 FIFO 提升指标、
零违约与强制断言、同种子可复现，以及 raw_results / summary.csv / charts 落盘格式。

运行：cd backend && pytest tests/test_experiments.py -q
"""

from __future__ import annotations

import csv

import pytest

from app.core.constants import AlgorithmType
from app.experiments import (
    DEFAULT_SCENARIOS,
    SMOKE_SCENARIOS,
    SUMMARY_FIELDS,
    export_raw_results,
    export_summary_csv,
    render_comparison_charts,
    run_batch,
)

FAST_GA = {"population_size": 6, "generations": 3}


def test_matrix_covers_all_scenarios():
    """实验矩阵必须 >= 20 组且覆盖基准、插单、设备故障、物料短缺、复合扰动五类场景。"""
    assert len(DEFAULT_SCENARIOS) >= 20
    assert {scenario for _, scenario, _ in DEFAULT_SCENARIOS} == {
        "baseline", "new_order", "machine_failure", "material_shortage", "hybrid",
    }
    assert len({exp_id for exp_id, _, _ in DEFAULT_SCENARIOS}) == len(DEFAULT_SCENARIOS)


def test_batch_produces_paired_records(benchmark_case):
    """每组场景产出 FIFO + GA 两条记录，且全部零违约、断言通过。"""
    records = run_batch(
        benchmark_case.orders, benchmark_case.resources,
        seed=42, scenarios=SMOKE_SCENARIOS, ga_config=FAST_GA,
    )
    assert len(records) == len(SMOKE_SCENARIOS) * 2
    by_exp: dict[str, list] = {}
    for r in records:
        by_exp.setdefault(r.experiment_id, []).append(r)
    for exp_id, pair in by_exp.items():
        algos = {r.algorithm for r in pair}
        assert AlgorithmType.FIFO in algos and AlgorithmType.GA_CONTRACT_NET in algos
        assert all(r.constraint_violations == 0 and r.assert_passed for r in pair)


def test_batch_relative_metrics(benchmark_case):
    """GA 记录含相对 FIFO 的提升指标（相对% 与百分点差）。"""
    records = run_batch(
        benchmark_case.orders, benchmark_case.resources,
        seed=42, scenarios=[("EXP001", "baseline", 0)], ga_config=FAST_GA,
    )
    ga = next(r for r in records if r.algorithm == AlgorithmType.GA_CONTRACT_NET)
    fifo = next(r for r in records if r.algorithm == AlgorithmType.FIFO)
    assert ga.on_time_pp_vs_fifo is not None
    assert ga.on_time_pp_vs_fifo == round(ga.on_time_rate - fifo.on_time_rate, 2)
    assert 0.0 <= ga.on_time_rate <= 100.0
    assert ga.util_rel_vs_fifo is not None


def test_batch_forces_constraint_assertion(monkeypatch, benchmark_case):
    """run_batch 必须在返回方案前调用 assert_schedule_valid，违约时立即抛出。"""
    def boom(*args, **kwargs):
        raise AssertionError("forced constraint violation")

    monkeypatch.setattr("app.experiments.runner.assert_schedule_valid", boom)
    with pytest.raises(AssertionError):
        run_batch(
            benchmark_case.orders, benchmark_case.resources,
            seed=42, scenarios=[("EXP001", "baseline", 0)], ga_config=FAST_GA,
        )


def test_batch_reproducible(benchmark_case):
    """同种子批量实验的确定性字段完全一致（reschedule_seconds 为墙钟耗时，排除）。"""
    scenarios = SMOKE_SCENARIOS[:2]
    a = run_batch(benchmark_case.orders, benchmark_case.resources, seed=42,
                  scenarios=scenarios, ga_config=FAST_GA)
    b = run_batch(benchmark_case.orders, benchmark_case.resources, seed=42,
                  scenarios=scenarios, ga_config=FAST_GA)
    keys = ["experiment_id", "algorithm", "seed", "on_time_rate", "machine_utilization",
            "changeover_count", "makespan", "on_time_pp_vs_fifo"]
    assert [tuple(getattr(r, k) for k in keys) for r in a] == [
        tuple(getattr(r, k) for k in keys) for r in b
    ]


def test_export_summary_csv_fields(tmp_path, benchmark_case):
    """summary.csv 必须严格使用规范 §13.3 的 16 个字段及顺序。"""
    records = run_batch(
        benchmark_case.orders, benchmark_case.resources,
        seed=42, scenarios=SMOKE_SCENARIOS[:1], ga_config=FAST_GA,
    )
    path = export_summary_csv(records, tmp_path / "summary.csv")
    with path.open(encoding="utf-8") as fh:
        header = next(csv.reader(fh))
    assert header == SUMMARY_FIELDS
    assert len(header) == 16


def test_export_raw_results_and_charts(tmp_path, benchmark_case):
    """raw_results 每组一份 JSON，charts 至少生成 5 张 SVG 对比图。"""
    records = run_batch(
        benchmark_case.orders, benchmark_case.resources,
        seed=42, scenarios=SMOKE_SCENARIOS, ga_config=FAST_GA,
    )
    raw_paths = export_raw_results(records, tmp_path)
    assert len(raw_paths) == len(SMOKE_SCENARIOS)
    assert all(p.exists() for p in raw_paths)
    chart_paths = render_comparison_charts(records, tmp_path / "charts")
    assert len(chart_paths) >= 5
    assert all(p.suffix == ".svg" and p.stat().st_size > 0 for p in chart_paths)
