# -*- coding: utf-8 -*-
"""设备资源基础 HTTP REST 路由（成员 C 负责，规范 §2 职责表）。

【模块定位】
提供全厂设备的只读查询接口：设备列表（含工艺能力、停机窗、实时状态）与资源完整快照。
本路由只做"调用 A 的 OrderService/ResourceRepository + 统一 ApiResponse 包装"，
不直接操作数据库 ORM、不修改 SimPy 状态，符合 C 的职责边界。

【调用方】app/main.py 白名单自动挂载；前端设备监控卡片与资源台账页。
"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from app.database.repositories import ResourceRepository
from app.database.session import get_db
from app.schemas import ApiResponse, MachineSchema, ResourceSnapshotSchema
from app.services.order_service import OrderService

router = APIRouter(prefix="/api/v1/machines", tags=["machines"])


@router.get("", response_model=ApiResponse[list[MachineSchema]])
def list_machines(db: Session = Depends(get_db)) -> ApiResponse[list[MachineSchema]]:
    """获取全厂设备列表（含兼容工序、单件工时与故障停机时间窗）。"""
    return ApiResponse(code=0, message="success", data=OrderService.list_machines(db))


@router.get("/snapshot", response_model=ApiResponse[ResourceSnapshotSchema])
def resource_snapshot(db: Session = Depends(get_db)) -> ApiResponse[ResourceSnapshotSchema]:
    """获取设备/工艺路线/换型矩阵/物料/人员的完整只读资源快照。

    该快照是成员 D 调度算法与成员 C 合同网协商的统一数据输入，
    保证排程过程中上下文自洽、无需频繁回查数据库。
    """
    return ApiResponse(code=0, message="success", data=ResourceRepository.load_resource_snapshot(db))


@router.get("/{machine_id}", response_model=ApiResponse[MachineSchema])
def get_machine(machine_id: str, db: Session = Depends(get_db)) -> ApiResponse[MachineSchema]:
    """按设备编号查询单台设备详情；不存在时由仓储层抛 NotFoundError 转 HTTP 404。"""
    machine = next((m for m in ResourceRepository.list_machines(db) if m.machine_id == machine_id), None)
    if machine is None:
        from app.core.exceptions import NotFoundError
        raise NotFoundError(f"设备 {machine_id} 不存在")
    return ApiResponse(code=0, message="success", data=machine)
