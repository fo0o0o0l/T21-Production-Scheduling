# -*- coding: utf-8 -*-
"""成员 D —— 批量对照实验命令行脚本（规范 §2 `scripts/run_experiments.py`）。

【运行方式】
    cd backend
    python ../scripts/run_experiments.py

【作用】
读取 data/generated/benchmark_case.json 基准算例，调用 app.experiments.run_batch
执行 FIFO vs GA 的 24 组公平对照实验（基准/插单/设备故障/物料短缺/复合扰动），并落盘：

- data/results/raw_results/EXPxxx.json：每组实验的原始记录（FIFO + GA 两条）；
- data/results/summary.csv：按规范 §13.3 字段顺序的汇总表；
- data/results/experiment_records.json：全部记录聚合 JSON；
- data/results/experiment_summary.json：按算法聚合的平均指标；
- data/results/charts/*.svg：按期交付率、利用率、换型次数、Makespan 与相对提升对比图。

【依赖边界】脚本只编排数据加载与结果落盘，算法逻辑全在 app.algorithms / app.experiments。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

# 让脚本能 import 到 backend 包下的 app 模块
PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.experiments import (  # noqa: E402
    DEFAULT_SCENARIOS,
    aggregate_summary,
    export_raw_results,
    export_summary_csv,
    render_comparison_charts,
    run_batch,
)
from app.schemas import BenchmarkCaseSchema  # noqa: E402


def algorithm_label(value: str) -> str:
    """实验日志中算法名称的可读映射。"""
    return {"FIFO": "FIFO 基线", "GA_CONTRACT_NET": "GA+合同网"}.get(value, value)


def main() -> None:
    """加载基准算例 -> 跑 24 组批量实验 -> 落盘原始 JSON / summary.csv / 图表。"""
    parser = argparse.ArgumentParser(description="T21 FIFO vs GA 批量对照实验")
    parser.add_argument("--population-size", type=int, default=55, help="GA 种群规模（默认 55）")
    parser.add_argument("--generations", type=int, default=40, help="GA 进化代数（默认 40）")
    parser.add_argument("--seed", type=int, default=None, help="覆盖基准算例种子")
    args = parser.parse_args()

    case_path = PROJECT_ROOT / "data" / "generated" / "benchmark_case.json"
    if not case_path.exists():
        raise FileNotFoundError(f"基准算例不存在: {case_path}")
    case = BenchmarkCaseSchema.model_validate(json.loads(case_path.read_text(encoding="utf-8")))
    seed = case.seed if args.seed is None else args.seed

    records = run_batch(
        case.orders,
        case.resources,
        seed=seed,
        ga_config={
            "population_size": args.population_size,
            "generations": args.generations,
            "local_search_rounds": 2,
        },
    )

    results_dir = PROJECT_ROOT / "data" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    # 清理上一次运行的旧产物，避免图表/原始记录残留造成误读。
    for stale in (results_dir / "raw_results", results_dir / "charts"):
        if stale.exists():
            shutil.rmtree(stale)

    raw_paths = export_raw_results(records, results_dir)
    export_summary_csv(records, results_dir / "summary.csv")
    (results_dir / "experiment_records.json").write_text(
        json.dumps([r.model_dump(mode="json") for r in records], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    summary = aggregate_summary(records)
    (results_dir / "experiment_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    chart_paths = render_comparison_charts(records, results_dir / "charts")

    print(
        f"实验完成：{len(records)} 条记录，{len({r.experiment_id for r in records})} 组场景，"
        f"原始 JSON {len(raw_paths)} 份，图表 {len(chart_paths)} 张"
    )
    for algo, stat in summary.items():
        print(
            f"  {algorithm_label(algo)}: 按期率={stat['on_time_rate']}% "
            f"利用率={stat['machine_utilization']}% 换型={stat['changeover_count']} "
            f"Makespan={stat['makespan']} 平均耗时={stat['reschedule_seconds']}s"
        )
    print(f"汇总表：{results_dir / 'summary.csv'}")
    print(f"图表目录：{results_dir / 'charts'}")


if __name__ == "__main__":
    main()
