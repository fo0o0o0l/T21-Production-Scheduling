# -*- coding: utf-8 -*-
"""成员 B：数字孪生与 SimPy 仿真模块公共出口（规范 §7.1）。

【模块职责】
基于 SimPy 离散事件引擎实现数字孪生产线：真实执行换型等待、物料扣减与到货补货、
人员占用与释放、设备故障停机，并对外暴露五个强类型入口；支持三类扰动事件注入，
为动态重调度提供只读状态同步能力。

【依赖边界】
只依赖 A 的公共契约（app.schemas / app.core.constants）与 SimPy 第三方库；
不依赖 agents / algorithms / database / 任何私有 engine 内核。

【调用方】
A 的端到端集成、E 的 API/WebSocket 路由，以及本模块单测 tests/test_simulation.py。
"""

from app.simulation.environment import (
    apply_schedule,
    create_simulation,
    get_simulation_state,
    inject_simulation_event,
    run_simulation,
)
from app.simulation.production_line import ProductionSimulation

__all__ = [
    "ProductionSimulation",
    "create_simulation",
    "apply_schedule",
    "run_simulation",
    "get_simulation_state",
    "inject_simulation_event",
]
