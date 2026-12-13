"""扰动事件注入与实时动态重调度对比接口（成员 E 负责）。

调用方：app/main.py 自动挂载；前端调度控制台现场注入三类扰动时调用。
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.api._runtime_bridge import runtime_bridge, ws_manager
from app.core.constants import EventType
from app.database.repositories import AgentEventRepository
from app.database.session import get_db
from app.schemas import ApiResponse, DisturbanceEventSchema, RescheduleComparisonSchema

router = APIRouter(prefix="/api/v1/events", tags=["events"])


class EventInjectRequest(BaseModel):
    """前端实时扰动注入请求体；给 POST /api/v1/events/inject 解析三类扰动参数使用。"""

    event_type: EventType
    event_time: float = Field(..., ge=0.0)
    payload: dict = Field(default_factory=dict)


@router.post("/inject", response_model=ApiResponse[RescheduleComparisonSchema])
async def inject_event(
    request: EventInjectRequest,
    db: Session = Depends(get_db),
) -> ApiResponse[RescheduleComparisonSchema]:
    """现场注入三类扰动、实时重调度并推送对比帧；给前端 SchedulingConsoleView 扰动注入弹窗调用。"""
    comparison = runtime_bridge.inject_event_and_reschedule(
        db,
        event_type=request.event_type,
        event_time=request.event_time,
        payload=request.payload,
    )
    await ws_manager.broadcast_json(
        {
            "type": "disturbance_rescheduled",
            "simulation_time": runtime_bridge.simulation_time,
            "data": comparison.model_dump(mode="json"),
        }
    )
    return ApiResponse(code=0, message="success", data=comparison)


@router.get("", response_model=ApiResponse[list[DisturbanceEventSchema]])
def list_events(
    event_type: EventType | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> ApiResponse[list[DisturbanceEventSchema]]:
    """查询历史扰动事件记录；给前端 systemStore.fetchEvents 与事件追溯调用。"""
    events = AgentEventRepository.list_events(db, event_type=event_type, limit=limit)
    return ApiResponse(code=0, message="success", data=events)
