"""动态扰动事件注入、滚动重调度触发与历史事件追溯编排服务（Service Layer）。

【模块定位】
- 本模块负责将三类突发产线异常（紧急插单 `NEW_ORDER`、设备故障 `MACHINE_FAILURE`、物料短缺 `MATERIAL_SHORTAGE`）
  统一编排进“SimPy 受理 -> `<5s` 滚动重调度 + C01~C10 断言 -> DB 持久化 -> 前后 KPI 对比返回”闭环；
- 同时也为历史扰动事件台账提供按类型筛选检索入口。

【调用方】`app/api/events.py`、`tests/test_services_layer.py`。
"""

from __future__ import annotations

from typing import Any
from sqlalchemy.orm import Session
from app.core.constants import EventType
from app.database.repositories import AgentEventRepository
from app.schemas import DisturbanceEventSchema, RescheduleComparisonSchema
from app.services.runtime_context import runtime_bridge


class EventService:
    """动态扰动注入与重调度对比业务编排服务类。"""

    @staticmethod
    def inject_event_and_reschedule(
        db: Session,
        event_type: EventType,
        event_time: float,
        payload: dict[str, Any],
    ) -> RescheduleComparisonSchema:
        """实时注入突发扰动、触发 `<5s` 局部重调度并持久化重调度前后对比结果。

        【调用方】`POST /api/v1/events/inject`。
        """
        return runtime_bridge.inject_event_and_reschedule(
            db,
            event_type=event_type,
            event_time=event_time,
            payload=payload,
        )

    @staticmethod
    def list_events(
        db: Session,
        event_type: EventType | None = None,
        limit: int = 100,
    ) -> list[DisturbanceEventSchema]:
        """倒序检索已落库的历史扰动事件列表（支持按事件类型与条数上限过滤）。

        【调用方】`GET /api/v1/events`。
        """
        return AgentEventRepository.list_events(db, event_type=event_type, limit=limit)
