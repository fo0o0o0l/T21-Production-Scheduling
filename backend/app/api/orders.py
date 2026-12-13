# -*- coding: utf-8 -*-
"""订单基础 HTTP REST 路由（成员 C 负责，规范 §2 职责表）。

【模块定位】
提供生产订单的标准 CRUD 接口（列表 / 详情 / 创建 / 状态更新 / 删除）。本路由层只做
"HTTP 入参解析 + 调用 A 的 OrderService 编排 + 统一 ApiResponse 包装"，不含任何业务逻辑，
业务规则（工艺路线校验、状态机守卫、删单保护）全部下沉在 A 的 Service 层，符合规范边界。

【调用方】app/main.py 白名单自动挂载；前端订单管理页与添单弹窗。
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.core.constants import OrderStatus
from app.database.session import get_db
from app.schemas import ApiResponse, OrderCreateSchema, OrderSchema
from app.services.order_service import OrderService

router = APIRouter(prefix="/api/v1/orders", tags=["orders"])


class OrderStatusUpdateRequest(BaseModel):
    """订单状态更新请求体（用于人工推进/回退订单生命周期）。"""
    status: OrderStatus = Field(..., description="目标订单状态")


@router.get("", response_model=ApiResponse[list[OrderSchema]])
def list_orders(
    status: OrderStatus | None = Query(default=None, description="按状态筛选"),
    db: Session = Depends(get_db),
) -> ApiResponse[list[OrderSchema]]:
    """分页查询订单列表，支持按生命周期状态筛选。"""
    return ApiResponse(code=0, message="success", data=OrderService.list_orders(db, status=status))


@router.get("/{order_id}", response_model=ApiResponse[OrderSchema])
def get_order(order_id: str, db: Session = Depends(get_db)) -> ApiResponse[OrderSchema]:
    """按订单编号查询单条详情；不存在时由 Service 抛 NotFoundError 转 HTTP 404。"""
    return ApiResponse(code=0, message="success", data=OrderService.get_order(db, order_id))


@router.post("", response_model=ApiResponse[OrderSchema])
def create_order(payload: OrderCreateSchema, db: Session = Depends(get_db)) -> ApiResponse[OrderSchema]:
    """创建新订单；Service 会先校验产品型号工艺路线存在性再落库。"""
    return ApiResponse(code=0, message="订单创建成功", data=OrderService.create_order(db, payload))


@router.patch("/{order_id}/status", response_model=ApiResponse[OrderSchema])
def update_order_status(
    order_id: str,
    request: OrderStatusUpdateRequest,
    db: Session = Depends(get_db),
) -> ApiResponse[OrderSchema]:
    """更新订单状态；Service 内含状态机守卫，禁止已完工订单回退为 PENDING。"""
    return ApiResponse(
        code=0,
        message="订单状态已更新",
        data=OrderService.update_order_status(db, order_id, request.status),
    )


@router.delete("/{order_id}", response_model=ApiResponse[dict])
def delete_order(order_id: str, db: Session = Depends(get_db)) -> ApiResponse[dict]:
    """删除未投产订单；加工中或已完工订单由 Service 拒绝删除以保护历史台账。"""
    OrderService.delete_order(db, order_id)
    return ApiResponse(code=0, message="订单已删除", data={"order_id": order_id})
