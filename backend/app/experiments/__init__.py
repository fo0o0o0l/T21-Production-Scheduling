# -*- coding: utf-8 -*-
"""成员 D：批量对照实验模块（FIFO vs GA 多场景同种子公平对比与结果导出）。

提供 run_batch 批量运行器、24 组实验矩阵、summary.csv / raw_results / SVG 图表导出，
输出 ExperimentRecordSchema 记录列表，供 A 汇总报告与 E 的实验对比页使用。
只依赖 A 公共契约与 algorithms 包。
"""

from app.experiments.runner import (
    DEFAULT_SCENARIOS,
    SMOKE_SCENARIOS,
    SUMMARY_FIELDS,
    aggregate_summary,
    export_raw_results,
    export_summary_csv,
    render_comparison_charts,
    run_batch,
)

__all__ = [
    "run_batch",
    "DEFAULT_SCENARIOS",
    "SMOKE_SCENARIOS",
    "SUMMARY_FIELDS",
    "aggregate_summary",
    "export_raw_results",
    "export_summary_csv",
    "render_comparison_charts",
]
