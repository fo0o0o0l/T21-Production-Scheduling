"""动态扰动事件注入、实时滚动重调度与历史事件追溯接口（成员 E 负责）。

【模块定位】
本模块承载任务书核心亮点场景之一 —— 产线运行期间遇到突发异常（紧急插单 / 设备突发故障 / 物料短缺）时，
系统如何在 **5 秒内** 锁定已完工与正在加工工序、吸收扰动并重排出满足 C01~C10 硬约束的新方案，
同时给出清晰的“重调度前后 KPI 与甘特条变动对比”。

【调用方】`app/main.py` 自动挂载；前端 `SchedulingConsoleView.vue` 事件注入面板与 `systemStore.js`。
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
    """前端现场注入突发扰动事件的请求体契约。

    【参数说明】
    - `event_type`：事件分类（`NEW_ORDER` / `MACHINE_FAILURE` / `MATERIAL_SHORTAGE`）；
    - `event_time`：扰动爆发时刻（仿真分钟）；
    - `payload`：对应类型的详情参数字典（服务端会在 `inject_event_and_reschedule` 内用对应的强类型 PayloadSchema 进一步检验）。
    """

    event_type: EventType
    event_time: float = Field(..., ge=0.0)
    payload: dict = Field(default_factory=dict)


@router.post("/inject", response_model=ApiResponse[RescheduleComparisonSchema])
async def inject_event(
    request: EventInjectRequest,
    db: Session = Depends(get_db),
) -> ApiResponse[RescheduleComparisonSchema]:
    """现场注入三类动态扰动、立即触发局部滚动重调度、落库并广播 `disturbance_rescheduled` 对比帧。

    【核心动作链路】
    1. 若系统尚无排产基线，先自动生成基线方案再同步到 `event_time`；
    2. 锁定 `COMPLETED` / `RUNNING` 工序（并正确处理被故障打断的任务），把新扰动合并进产线约束；
    3. 重排后执行 C01~C10 全套断言校验，记录真实重调度耗时（墙钟秒 <= 5s）并持久化事件与方案；
    4. 通过 WebSocket 向前端推送 `"disturbance_rescheduled"` 事件通知面板自动更新。
    """
    comparison = runtime_bridge.inject_event_and_reschedule(
        db,
        event_type=request.event_type,
        event_time=request.event_time,
        payload=request.payload,
    )
    # 异步广播重调度对比数据包，让所有在线监控端同步收到告警与最新甘特图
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
    """倒序检索历史已注入的扰动事件列表（支持按事件类型过滤与限制返回条数）。

    【调用方】前端 `systemStore.fetchEvents()` 与异常事件日志表格。
    """
    events = AgentEventRepository.list_events(db, event_type=event_type, limit=limit)
    return ApiResponse(code=0, message="success", data=events)
