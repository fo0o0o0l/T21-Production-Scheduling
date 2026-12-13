"""数字孪生仿真控制路由与 WebSocket 实时推送接口（成员 E 负责）。

调用方：app/main.py 自动挂载；前端通过 /api/v1/simulation/* 与 WS /ws/simulation 访问。
"""

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.api._runtime_bridge import runtime_bridge, ws_manager
from app.database.repositories import AgentEventRepository, ResourceRepository
from app.database.session import SessionLocal, get_db
from app.schemas import ApiResponse, SimulationStateSchema

# HTTP 路由与 WebSocket 独立实例化，防止 WS 路径被加上 /api/v1/simulation 前缀
router = APIRouter(prefix="/api/v1/simulation", tags=["simulation"])
ws_router = APIRouter(tags=["websocket"])


class SimulationStartRequest(BaseModel):
    """启动仿真请求体；给 POST /api/v1/simulation/start 解析参数使用。"""

    seed: int = 42
    step_minutes: float = Field(default=0.0, ge=0.0)


class SimulationStepRequest(BaseModel):
    """仿真单步推进请求体；给 POST /api/v1/simulation/step 解析目标时刻或步长使用。"""

    until: float | None = Field(default=None, ge=0.0)
    delta_minutes: float = Field(default=15.0, gt=0.0)


@router.get("/state", response_model=ApiResponse[SimulationStateSchema])
def get_simulation_state(db: Session = Depends(get_db)) -> ApiResponse[SimulationStateSchema]:
    """只读返回当前数字孪生状态快照；给前端监控页轮询或测试校验调用。"""
    state = runtime_bridge.ensure_state(db)
    return ApiResponse(code=0, message="success", data=state)


@router.get("/overview", response_model=ApiResponse[dict])
def get_simulation_overview(db: Session = Depends(get_db)) -> ApiResponse[dict]:
    """一次返回监控/订单/Agent 页面所需全量快照与过渡模式标识；给 frontend systemStore.fetchOverview 调用。"""
    state = runtime_bridge.ensure_state(db)
    resources = ResourceRepository.load_resource_snapshot(db, current_time=state.simulation_time)
    db_msgs = AgentEventRepository.list_messages(db, limit=100)
    messages = db_msgs or runtime_bridge.agent_messages
    return ApiResponse(
        code=0,
        message="success",
        data={
            "data_mode": runtime_bridge.data_mode,
            "running": runtime_bridge.running,
            "state": state.model_dump(mode="json"),
            "resources": resources.model_dump(mode="json"),
            "latest_schedule": runtime_bridge.latest_schedule.model_dump(mode="json")
            if runtime_bridge.latest_schedule
            else None,
            "agent_statuses": [a.model_dump(mode="json") for a in runtime_bridge.get_agent_statuses(db)],
            "agent_messages": [m.model_dump(mode="json") for m in messages],
        },
    )


@router.post("/start", response_model=ApiResponse[SimulationStateSchema])
async def start_simulation(
    payload: SimulationStartRequest = SimulationStartRequest(),
    db: Session = Depends(get_db),
) -> ApiResponse[SimulationStateSchema]:
    """启动仿真并广播 state_update；给前端 LineMonitorView「启动仿真」按钮调用。"""
    state = runtime_bridge.start(db, step_minutes=payload.step_minutes)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=state)


@router.post("/step", response_model=ApiResponse[SimulationStateSchema])
async def step_simulation(
    payload: SimulationStepRequest = SimulationStepRequest(),
    db: Session = Depends(get_db),
) -> ApiResponse[SimulationStateSchema]:
    """推进仿真时钟并推送状态；给前端 LineMonitorView「步进 +15 分钟」按钮调用。"""
    state = runtime_bridge.step(db, until=payload.until, delta_minutes=payload.delta_minutes)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=state)


@router.post("/stop", response_model=ApiResponse[SimulationStateSchema])
async def stop_simulation(db: Session = Depends(get_db)) -> ApiResponse[SimulationStateSchema]:
    """暂停仿真并推送状态；给前端 LineMonitorView「停止」按钮调用。"""
    state = runtime_bridge.stop(db)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=state)


@router.post("/reset", response_model=ApiResponse[SimulationStateSchema])
async def reset_simulation(db: Session = Depends(get_db)) -> ApiResponse[SimulationStateSchema]:
    """重置仿真时钟到 0.0 并还原数据库基准状态；给前端 LineMonitorView「重置」按钮调用。"""
    state = runtime_bridge.reset(db)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=state)


@ws_router.websocket("/ws/simulation")
async def simulation_websocket(websocket: WebSocket) -> None:
    """WebSocket 实时通道（建连即推首帧状态、支持 ping 心跳、异常断开安全清理）；给前端 wsClient.js 连接。"""
    await ws_manager.connect(websocket)
    try:
        with SessionLocal() as db:
            state = runtime_bridge.ensure_state(db)
            await websocket.send_json(
                {
                    "type": "state_update",
                    "simulation_time": state.simulation_time,
                    "data": state.model_dump(mode="json"),
                }
            )
        while True:
            # 维持连接并响应前端心跳 ping
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_json({"type": "pong", "simulation_time": runtime_bridge.simulation_time})
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception:
        ws_manager.disconnect(websocket)
