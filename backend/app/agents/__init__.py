# -*- coding: utf-8 -*-
"""成员 C：多 Agent 与合同网协商模块公共出口（规范 §7.2）。

【模块职责】
实现 OrderAgent / DeviceAgent / MaterialAgent / SchedulerAgent 四类实例化 Agent、
统一消息总线 MessageBus 与 FIPA 合同网协议（CFP→PROPOSE→ACCEPT/REJECT→INFORM），
并对外暴露五个强类型入口；订单/设备/Agent 基础 API 路由见 app/api/{orders,machines,agents}.py。

【依赖边界】
只依赖 A 的公共契约（app.schemas / app.core.constants）；全局调度通过 optimizer_fn 注入，
不实现调度算法、不操作数据库、不修改 SimPy 内核状态。

【调用方】
A 的端到端集成、E 的 API，以及本模块单测 tests/test_agents.py。
"""

from app.agents.environment import (
    check_materials,
    create_agent_context,
    evaluate_bid,
    negotiate_and_optimize,
    send_message,
)
from app.agents.message_bus import MessageBus
from app.agents.negotiators import (
    DeviceAgent,
    MaterialAgent,
    OrderAgent,
    SchedulerAgent,
    build_agents_from_state,
)

__all__ = [
    "create_agent_context",
    "send_message",
    "evaluate_bid",
    "check_materials",
    "negotiate_and_optimize",
    "MessageBus",
    "OrderAgent",
    "DeviceAgent",
    "MaterialAgent",
    "SchedulerAgent",
    "build_agents_from_state",
]
