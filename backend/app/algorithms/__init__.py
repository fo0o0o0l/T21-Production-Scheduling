# -*- coding: utf-8 -*-
"""成员 D：调度算法、约束断言、动态重调度与批量实验模块公共出口（规范 §7.3）。

【模块职责】
实现 FIFO / 启发式 / GA+合同网 / NSGA-II 多目标优化，C01~C10 十项硬约束独立校验与自动断言，
5 秒内局部重调度前后对比，以及统一口径 KPI 计算；配套 experiments/ 批量对照实验。

【依赖边界】
只依赖 A 的公共契约（app.schemas / app.core.constants）与本包子模块；
不依赖 engine / agents / simulation / database，不直接操作 ORM 或 FastAPI 路由。

【调用方】
成员 C 的 optimizer_fn 注入、E 的调度/实验 API（经 RuntimeBridge 代理）、
A 的端到端集成，以及本模块单测 tests/test_algorithms*.py。
"""

from app.algorithms.scheduler import (
    assert_schedule_valid,
    calculate_metrics,
    optimize,
    reschedule,
    run_fifo,
    run_heuristic,
    validate_schedule,
)

__all__ = [
    "run_fifo",
    "run_heuristic",
    "optimize",
    "validate_schedule",
    "assert_schedule_valid",
    "reschedule",
    "calculate_metrics",
]
