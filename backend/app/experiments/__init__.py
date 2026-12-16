# -*- coding: utf-8 -*-
"""成员 D：批量对照实验模块（FIFO vs GA 多场景同种子公平对比）。

提供 run_batch 批量运行器，输出 ExperimentRecordSchema 记录列表，
供 A 汇总报告与 E 的实验对比页使用。只依赖 A 公共契约与 algorithms 包。
"""

from app.experiments.runner import DEFAULT_SCENARIOS, run_batch

__all__ = ["run_batch", "DEFAULT_SCENARIOS"]
