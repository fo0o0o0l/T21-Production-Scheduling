# -*- coding: utf-8 -*-
"""多智能体基础 HTTP REST 路由（成员 C 负责，规范 §2 职责表）。

【模块定位】
提供合同网协商日志检索与四类 Agent 上下文查询接口：
1. ``GET /api/v1/agents/messages``  按任务/原语类型检索历史协商报文（前端协同中心时间线）；
2. ``GET /api/v1/agents/context``   依据当前产线只读快照构造四类 Agent 运行上下文。

本路由只读取 A 的 Repository 数据与公共契约，调用成员 C 的 ``create_agent_context`` 构造上下文；
不直接修改 SimPy 内部状态、不实现调度算法，符合 C 的职责边界。

【调用方】app/main.py 白名单自动挂载；前端多智能体协同中心视图。
"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from app.agents import create_agent_context
from app.core.constants import MessageType
from app.database.repositories import AgentEventRepository, ResourceRepository
from app.database.session import get_db
from app.schemas import (
    AgentContextSchema,
    AgentMessageSchema,
    ApiResponse,
    OrderSchema,
    SimulationStateSchema,
)

router = APIRouter(prefix="/api/v1/agents", tags=["agents"])


@router.get("/messages", response_model=ApiResponse[list[AgentMessageSchema]])
def list_agent_messages(
    task_id: str | None = Query(default=None, description="按关联任务筛选"),
    message_type: MessageType | None = Query(default=None, description="按合同网原语筛选"),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> ApiResponse[list[AgentMessageSchema]]:
    """按写入先后顺序检索合同网协商日志（CFP/PROPOSE/ACCEPT/REJECT/INFORM）。"""
    messages = AgentEventRepository.list_messages(db, task_id=task_id, message_type=message_type, limit=limit)
    return ApiResponse(code=0, message="success", data=messages)


@router.get("/context", response_model=ApiResponse[AgentContextSchema])
def agent_context(db: Session = Depends(get_db)) -> ApiResponse[AgentContextSchema]:
    """依据当前产线只读快照构造 Order/Device/Material/Scheduler 四类 Agent 上下文。

    【数据来源】订单来自 OrderRepository，设备/人员/物料来自 ResourceRepository，
    任务清单本接口不加载（保持轻量），足以支撑前端角色卡片与规模统计。
    """
    from app.database.repositories import OrderRepository

    resources = ResourceRepository.load_resource_snapshot(db)
    orders: list[OrderSchema] = OrderRepository.list_all(db)
    state = SimulationStateSchema(
        simulation_time=resources.current_time,
        machines=resources.machines,
        orders=orders,
        tasks=[],
        materials=resources.materials,
        workers=resources.workers,
    )
    context = create_agent_context(state)
    return ApiResponse(code=0, message="success", data=context)
