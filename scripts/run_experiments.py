# -*- coding: utf-8 -*-
"""成员 D —— 批量对照实验命令行脚本（规范 §2 `scripts/run_experiments.py`）。

【运行方式】
    cd backend
    python ../scripts/run_experiments.py

【作用】
读取 data/generated/benchmark_case.json 基准算例，调用 app.experiments.run_batch
执行 FIFO vs GA 多场景对照实验，把 ExperimentRecordSchema 记录与聚合统计写入
data/results/experiment_records.json / experiment_summary.json，供报告与答辩直接引用。

【依赖边界】脚本只编排数据加载与结果落盘，算法逻辑全在 app.algorithms / app.experiments。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# 让脚本能 import 到 backend 包下的 app 模块
PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.experiments import run_batch  # noqa: E402
from app.schemas import BenchmarkCaseSchema  # noqa: E402


def main() -> None:
    """加载基准算例 -> 跑批量实验 -> 落盘记录与聚合统计。"""
    case_path = PROJECT_ROOT / "data" / "generated" / "benchmark_case.json"
    if not case_path.exists():
        raise FileNotFoundError(f"基准算例不存在: {case_path}")
    case = BenchmarkCaseSchema.model_validate(json.loads(case_path.read_text(encoding="utf-8")))
    records = run_batch(case.orders, case.resources, seed=case.seed)

    results_dir = PROJECT_ROOT / "data" / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    records_json = [r.model_dump(mode="json") for r in records]
    (results_dir / "experiment_records.json").write_text(
        json.dumps(records_json, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 聚合统计：分别统计 FIFO 与 GA 的平均交付率 / 利用率 / 换型次数
    summary: dict[str, dict] = {}
    for r in records:
        bucket = summary.setdefault(r.algorithm.value, {
            "count": 0, "on_time_rate": 0.0, "machine_utilization": 0.0, "changeover_count": 0,
        })
        bucket["count"] += 1
        bucket["on_time_rate"] += r.on_time_rate
        bucket["machine_utilization"] += r.machine_utilization
        bucket["changeover_count"] += r.changeover_count
    for algo, acc in summary.items():
        n = max(1, acc["count"])
        acc["on_time_rate"] = round(acc["on_time_rate"] / n, 2)
        acc["machine_utilization"] = round(acc["machine_utilization"] / n, 2)
        acc["changeover_count"] = round(acc["changeover_count"] / n, 2)

    (PROJECT_ROOT / "data/results/experiment_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"实验完成：{len(records)} 条记录，涉及 {len({r.experiment_id for r in records})} 组场景")
    for algo, stat in summary.items():
        print(f"  {algorithm_label(algo)}: 按期率={stat['on_time_rate']}% 利用率={stat['machine_utilization']}% "
              f"换型={stat['changeover_count']}")


def algorithm_label(value: str) -> str:
    """实验日志中算法名称的可读映射。"""
    return {"FIFO": "FIFO 基线", "GA_CONTRACT_NET": "GA+合同网"}.get(value, value)


if __name__ == "__main__":
    main()
