# -*- coding: utf-8 -*-
"""成员 D —— 批量对照实验运行器与结果导出（FIFO vs GA，多场景同种子公平对照）。

【模块定位】
按论文实验方法学执行"控制变量法"批量实验：在完全相同的订单/资源副本与随机种子下，
分别运行 FIFO 基线与 GA_CONTRACT_NET 优化方案，统计按期交付率、设备利用率、换型次数、
Makespan 及 GA 相对 FIFO 的提升百分比（%）与百分点差（pp），产出可直接写入
`summary.csv`、`raw_results/*.json` 与对比图表的 ExperimentRecordSchema 记录。

【24 组实验矩阵（规范 §13.2）】
- EXP001~EXP005：无扰动基准场景；
- EXP006~EXP010：动态插单场景（priority=3 急单）；
- EXP011~EXP015：设备故障场景（关键设备停机 40~90 分钟）；
- EXP016~EXP020：物料短缺场景（核心物料库存突减 + 补货延迟）；
- EXP021~EXP024：复合扰动场景（插单 + 设备故障 + 物料短缺叠加）。

【公平性】同一实验组内 FIFO 与 GA 严格使用同一订单集、设备配置、换型矩阵、物料到货表、
人员配置与随机种子；不得只保留均值，原始 JSON 保留每一组记录。

【硬约束强制断言】每条方案返回前都调用 ``assert_schedule_valid``，任何 C01~C10 违约
都会立即抛出 AssertionError，杜绝"带病指标"进入实验报告。

【依赖边界】只依赖 A 公共契约与本包 algorithms，不依赖 engine/B/C/database。
"""

from __future__ import annotations

import csv
import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.algorithms.scheduler import assert_schedule_valid, optimize, run_fifo
from app.core.constants import AlgorithmType
from app.schemas import (
    ExperimentRecordSchema,
    MaterialArrivalSchema,
    OrderSchema,
    ResourceSnapshotSchema,
    TimeWindowSchema,
)

# 24 组实验矩阵：(实验编号, 场景分类, 种子偏移)，与规范 §13.2 的 EXP001~EXP024 一一对应。
DEFAULT_SCENARIOS: list[tuple[str, str, int]] = (
    [(f"EXP{i:03d}", "baseline", i - 1) for i in range(1, 6)]
    + [(f"EXP{i:03d}", "new_order", i - 1) for i in range(6, 11)]
    + [(f"EXP{i:03d}", "machine_failure", i - 1) for i in range(11, 16)]
    + [(f"EXP{i:03d}", "material_shortage", i - 1) for i in range(16, 21)]
    + [(f"EXP{i:03d}", "hybrid", i - 1) for i in range(21, 25)]
)

# 单元测试用轻量冒烟场景，避免每次回归都跑满 24 组完整 GA。
SMOKE_SCENARIOS: list[tuple[str, str, int]] = [
    ("EXP001", "baseline", 0),
    ("EXP003", "new_order", 2),
    ("EXP005", "machine_failure", 4),
]

# 规范 §13.3 规定的 summary.csv 字段顺序（不得增删或调序）。
SUMMARY_FIELDS: list[str] = [
    "experiment_id", "scenario", "algorithm", "seed", "order_count", "on_time_rate",
    "on_time_rel_vs_fifo", "on_time_pp_vs_fifo", "machine_utilization", "util_rel_vs_fifo",
    "changeover_count", "total_setup_time", "makespan", "reschedule_seconds",
    "constraint_violations", "assert_passed",
]

_FAILURE_MACHINES = ["M001", "M002", "M004", "M005", "M007", "M008"]


def _add_rush_order(
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    rng: random.Random,
    index: int,
) -> None:
    """注入一张 priority=3 的紧急插单（型号/批量/交期由种子确定，保证可复现）。"""
    product = ["A", "B", "C", "D"][index % 4]
    quantity = rng.randint(6, 12)
    release = round(30.0 + rng.randint(0, 30), 1)
    due = round(release + quantity * 7.2 * rng.uniform(1.25, 1.55) + 40.0, 1)
    candidate_id = f"O{100 + index:03d}"
    existing = {o.order_id for o in orders}
    while candidate_id in existing:
        index += 1
        candidate_id = f"O{100 + index:03d}"
    orders.append(OrderSchema(
        order_id=candidate_id,
        product_type=product,
        quantity=quantity,
        priority=3,
        release_time=release,
        due_time=due,
    ))
    # 插单带来的新增 BOM 需求必须有对应采购到货，否则总供给不足会被 C05 判为不可行。
    material_map = {m.material_id: m for m in resources.materials}
    for step in resources.process_routes:
        if step.product_type != product:
            continue
        for req in step.material_requirements:
            material = material_map.get(req.material_id)
            if material is not None:
                material.replenishments.append(MaterialArrivalSchema(
                    arrival_time=round(180.0 + 5.0 * index, 1),
                    quantity=round(req.quantity_per_unit * quantity + 3.0, 1),
                ))


def _mutate_scenario(
    scenario: str,
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    rng: random.Random,
) -> tuple[list[OrderSchema], ResourceSnapshotSchema]:
    """按场景对订单/资源副本施加一致的扰动（两种算法共用同一副本，保证公平对照）。"""
    o_copy = [o.model_copy(deep=True) for o in orders]
    r_copy = resources.model_copy(deep=True)

    # 所有场景统一做小幅交期扰动，模拟订单交期在真实排产中的动态变化。
    for o in o_copy:
        o.due_time = round(o.due_time * rng.uniform(0.92, 1.05), 1)

    if scenario in ("new_order", "hybrid"):
        _add_rush_order(o_copy, r_copy, rng, 0)
        if scenario == "hybrid":
            _add_rush_order(o_copy, r_copy, rng, 1)

    if scenario in ("machine_failure", "hybrid") and r_copy.machines:
        machine = next(
            (m for m in r_copy.machines if m.machine_id == rng.choice(_FAILURE_MACHINES)),
            r_copy.machines[0],
        )
        down_start = round(40.0 + rng.randint(0, 45), 1)
        down_end = round(down_start + rng.randint(40, 90), 1)
        machine.unavailable_windows.append(
            TimeWindowSchema(start_time=down_start, end_time=down_end, reason="exp_fault")
        )

    if scenario in ("material_shortage", "hybrid") and r_copy.materials:
        material = r_copy.materials[rng.randrange(len(r_copy.materials))]
        # 库存突减 + 首批补货延迟，制造真实缺料等待（总供给仍大于总需求，保证可行）。
        material.stock_quantity = max(15.0, round(material.stock_quantity - rng.uniform(35.0, 65.0), 1))
        if material.replenishments:
            first = material.replenishments[0]
            material.replenishments[0] = MaterialArrivalSchema(
                arrival_time=round(first.arrival_time + rng.uniform(20.0, 40.0), 1),
                quantity=first.quantity,
            )
    return o_copy, r_copy


def _to_record(
    exp_id: str,
    scenario: str,
    algorithm: AlgorithmType,
    seed: int,
    result,
    order_count: int,
    fifo_obj=None,
) -> ExperimentRecordSchema:
    """把调度结果转换为 ExperimentRecordSchema，并按需计算相对 FIFO 的提升指标。"""
    obj = result.objective_values
    rel = pp = util_rel = None
    if fifo_obj is not None:
        pp = round(obj.on_time_delivery_rate - fifo_obj.on_time_delivery_rate, 2)
        rel = (round(pp / fifo_obj.on_time_delivery_rate * 100.0, 2)
               if fifo_obj.on_time_delivery_rate > 0 else None)
        util_rel = (round((obj.machine_utilization - fifo_obj.machine_utilization)
                          / fifo_obj.machine_utilization * 100.0, 2)
                    if fifo_obj.machine_utilization > 0 else None)
    return ExperimentRecordSchema(
        experiment_id=exp_id,
        scenario=scenario,
        algorithm=algorithm,
        seed=seed,
        order_count=max(1, order_count),
        on_time_rate=obj.on_time_delivery_rate,
        on_time_rel_vs_fifo=rel,
        on_time_pp_vs_fifo=pp,
        machine_utilization=obj.machine_utilization,
        util_rel_vs_fifo=util_rel,
        changeover_count=obj.changeover_count,
        total_setup_time=obj.total_setup_time,
        makespan=obj.makespan,
        reschedule_seconds=result.runtime_seconds,
        constraint_violations=len(result.violations),
        assert_passed=result.assert_passed,
    )


def run_batch(
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    seed: int = 42,
    scenarios: list[tuple[str, str, int]] | None = None,
    ga_config: dict[str, Any] | None = None,
) -> list[ExperimentRecordSchema]:
    """执行批量对照实验，返回每组每算法的 ExperimentRecordSchema 记录列表。

    :param orders: 基准订单集。
    :param resources: 基准资源快照。
    :param seed: 基础随机种子。
    :param scenarios: 可选自定义场景列表，缺省用 DEFAULT_SCENARIOS 24 组。
    :param ga_config: 可选 GA 超参数覆盖（population_size / generations 等）。
    :return: 实验记录列表（每组含 FIFO 与 GA 两条）。
    """
    scenarios = scenarios or DEFAULT_SCENARIOS
    ga_config = {
        "population_size": 30,
        "generations": 25,
        **(ga_config or {}),
    }
    records: list[ExperimentRecordSchema] = []
    for exp_id, scenario, offset in scenarios:
        exp_seed = seed + offset
        rng = random.Random(exp_seed)
        scenario_orders, scenario_res = _mutate_scenario(scenario, orders, resources, rng)

        fifo = run_fifo(scenario_orders, scenario_res, config={"seed": exp_seed})
        ga = optimize(scenario_orders, scenario_res, config={"seed": exp_seed, **ga_config})
        # 硬性要求：方案返回前强制自动断言 C01~C10，任何违约立即中止实验。
        assert_schedule_valid(fifo, scenario_res, scenario_orders)
        assert_schedule_valid(ga, scenario_res, scenario_orders)

        records.append(_to_record(
            exp_id, scenario, AlgorithmType.FIFO, exp_seed, fifo, len(scenario_orders)
        ))
        records.append(_to_record(
            exp_id, scenario, AlgorithmType.GA_CONTRACT_NET, exp_seed, ga,
            len(scenario_orders), fifo_obj=fifo.objective_values,
        ))
    return records


def group_by_experiment(
    records: list[ExperimentRecordSchema],
) -> dict[str, list[ExperimentRecordSchema]]:
    """按实验编号分组，便于逐组落盘原始 JSON。"""
    grouped: dict[str, list[ExperimentRecordSchema]] = defaultdict(list)
    for record in records:
        grouped[record.experiment_id].append(record)
    return dict(grouped)


def export_raw_results(
    records: list[ExperimentRecordSchema],
    output_dir: Path,
) -> list[Path]:
    """把每组实验的配置与 FIFO/GA 原始记录写入 ``raw_results/EXPxxx.json``。"""
    raw_dir = output_dir / "raw_results"
    raw_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for exp_id, group in sorted(group_by_experiment(records).items()):
        payload = {
            "experiment_id": exp_id,
            "scenario": group[0].scenario,
            "seed": group[0].seed,
            "order_count": group[0].order_count,
            "records": [r.model_dump(mode="json") for r in group],
        }
        path = raw_dir / f"{exp_id}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        paths.append(path)
    return paths


def export_summary_csv(records: list[ExperimentRecordSchema], summary_path: Path) -> Path:
    """按规范 §13.3 字段顺序写出 ``summary.csv``。"""
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    with summary_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=SUMMARY_FIELDS)
        writer.writeheader()
        for record in records:
            row = record.model_dump(mode="json")
            writer.writerow({field: row.get(field) for field in SUMMARY_FIELDS})
    return summary_path


def aggregate_summary(records: list[ExperimentRecordSchema]) -> dict[str, dict[str, float]]:
    """按算法聚合平均指标，供命令行日志与 report 引用。"""
    buckets: dict[str, dict[str, float]] = {}
    for record in records:
        bucket = buckets.setdefault(record.algorithm.value, {
            "count": 0, "on_time_rate": 0.0, "machine_utilization": 0.0,
            "changeover_count": 0.0, "makespan": 0.0, "reschedule_seconds": 0.0,
        })
        bucket["count"] += 1
        bucket["on_time_rate"] += record.on_time_rate
        bucket["machine_utilization"] += record.machine_utilization
        bucket["changeover_count"] += record.changeover_count
        bucket["makespan"] += record.makespan
        bucket["reschedule_seconds"] += record.reschedule_seconds
    for bucket in buckets.values():
        n = max(1, int(bucket["count"]))
        for field in ("on_time_rate", "machine_utilization", "changeover_count", "makespan", "reschedule_seconds"):
            bucket[field] = round(bucket[field] / n, 2)
    return buckets


def _bar_chart_svg(
    title: str,
    categories: list[str],
    series: list[tuple[str, list[float], str]],
    y_max: float,
    y_label: str,
) -> str:
    """纯 Python 生成分组柱状图 SVG（不引入 matplotlib 等额外依赖）。"""
    width = max(720, 150 + len(categories) * 78)
    height = 420
    left, right, top, bottom = 70, 25, 55, 90
    plot_w = width - left - right
    plot_h = height - top - bottom
    y_max = max(y_max, 1e-6)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{width / 2}" y="28" text-anchor="middle" font-family="sans-serif" '
        f'font-size="18" font-weight="bold" fill="#1f2937">{title}</text>',
    ]
    # y 轴网格与刻度
    for tick in range(5):
        value = y_max * tick / 4
        y = top + plot_h - plot_h * tick / 4
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" '
            f'stroke="#e5e7eb" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" font-family="sans-serif" '
            f'font-size="11" fill="#4b5563">{value:.0f}</text>'
        )
    parts.append(
        f'<text x="18" y="{top + plot_h / 2:.1f}" transform="rotate(-90 18 {top + plot_h / 2:.1f})" '
        f'text-anchor="middle" font-family="sans-serif" font-size="12" fill="#374151">{y_label}</text>'
    )
    group_w = plot_w / max(len(categories), 1)
    bar_w = min(22.0, group_w / (len(series) + 0.8))
    for cat_idx, category in enumerate(categories):
        center = left + group_w * (cat_idx + 0.5)
        for s_idx, (_, values, color) in enumerate(series):
            value = max(0.0, values[cat_idx])
            bar_h = plot_h * min(value, y_max) / y_max
            x = center - bar_w * len(series) / 2 + s_idx * bar_w
            y = top + plot_h - bar_h
            parts.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w - 2:.1f}" height="{bar_h:.1f}" '
                f'fill="{color}" rx="2"/>'
            )
            parts.append(
                f'<text x="{x + (bar_w - 2) / 2:.1f}" y="{y - 4:.1f}" text-anchor="middle" '
                f'font-family="sans-serif" font-size="10" fill="#374151">{value:.1f}</text>'
            )
        parts.append(
            f'<text x="{center:.1f}" y="{top + plot_h + 20:.1f}" text-anchor="middle" '
            f'font-family="sans-serif" font-size="11" fill="#374151">{category}</text>'
        )
    # 图例
    legend_x = left
    for name, _, color in series:
        parts.append(f'<rect x="{legend_x}" y="{height - 45}" width="14" height="14" fill="{color}" rx="2"/>')
        parts.append(
            f'<text x="{legend_x + 20}" y="{height - 34}" font-family="sans-serif" '
            f'font-size="12" fill="#374151">{name}</text>'
        )
        legend_x += 150
    parts.append("</svg>")
    return "\n".join(parts)


def render_comparison_charts(
    records: list[ExperimentRecordSchema],
    chart_dir: Path,
) -> list[Path]:
    """按场景类别聚合 FIFO/GA 指标并落盘 SVG 对比图，返回生成的文件路径列表。"""
    chart_dir.mkdir(parents=True, exist_ok=True)
    scenario_order = ["baseline", "new_order", "machine_failure", "material_shortage", "hybrid"]
    grouped: dict[tuple[str, str], list[ExperimentRecordSchema]] = defaultdict(list)
    for record in records:
        grouped[(record.scenario, record.algorithm.value)].append(record)

    categories = [s for s in scenario_order if any(s == key[0] for key in grouped)]
    metrics = [
        ("on_time_rate", "按期交付率（%）", "平均按期交付率对比", "on_time_rate.svg"),
        ("machine_utilization", "设备利用率（%）", "平均设备利用率对比", "machine_utilization.svg"),
        ("changeover_count", "换型次数", "平均换型次数对比", "changeover_count.svg"),
        ("makespan", "Makespan（分钟）", "平均 Makespan 对比", "makespan.svg"),
    ]
    paths: list[Path] = []
    for field, y_label, title, filename in metrics:
        fifo_values, ga_values = [], []
        for scenario in categories:
            for algorithm, target in (("FIFO", fifo_values), ("GA_CONTRACT_NET", ga_values)):
                bucket = grouped.get((scenario, algorithm), [])
                target.append(
                    round(sum(getattr(r, field) for r in bucket) / len(bucket), 2) if bucket else 0.0
                )
        y_max = max(fifo_values + ga_values + [1.0]) * 1.15
        svg = _bar_chart_svg(
            title, categories,
            [("FIFO 基线", fifo_values, "#94a3b8"), ("GA+合同网", ga_values, "#2563eb")],
            y_max, y_label,
        )
        path = chart_dir / filename
        path.write_text(svg, encoding="utf-8")
        paths.append(path)

    # 相对提升图：逐组 GA 相对 FIFO 的交付率/利用率提升百分比。
    experiment_ids = sorted({r.experiment_id for r in records})
    ga_map = {r.experiment_id: r for r in records if r.algorithm == AlgorithmType.GA_CONTRACT_NET}
    on_time_rel = [ga_map[e].on_time_rel_vs_fifo or 0.0 for e in experiment_ids]
    util_rel = [ga_map[e].util_rel_vs_fifo or 0.0 for e in experiment_ids]
    y_max = max(on_time_rel + util_rel + [1.0]) * 1.15
    svg = _bar_chart_svg(
        "GA 相对 FIFO 的提升（%）", experiment_ids,
        [("按期交付率相对提升", on_time_rel, "#16a34a"), ("设备利用率相对提升", util_rel, "#f59e0b")],
        y_max, "相对提升（%）",
    )
    path = chart_dir / "ga_relative_improvement.svg"
    path.write_text(svg, encoding="utf-8")
    paths.append(path)
    return paths
