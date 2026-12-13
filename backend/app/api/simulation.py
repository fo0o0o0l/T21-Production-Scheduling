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

router = APIRouter(prefix="/api/v1/simulation", tags=["simulation"])
ws_router = APIRouter(tags=["websocket"])


class SimulationStartRequest(BaseModel):
    """启动仿真请求体。"""

    seed: int = 42
    step_minutes: float = Field(default=0.0, ge=0.0)


class SimulationStepRequest(BaseModel):
    """仿真步进请求体。"""

    until: float | None = Field(default=None, ge=0.0)
    delta_minutes: float = Field(default=15.0, gt=0.0)


@router.get("/state", response_model=ApiResponse[SimulationStateSchema])
def get_simulation_state(db: Session = Depends(get_db)) -> ApiResponse[SimulationStateSchema]:
    """只读获取当前数字孪生仿真快照。"""
    state = runtime_bridge.ensure_state(db)
    return ApiResponse(code=0, message="success", data=state)


@router.get("/overview", response_model=ApiResponse[dict])
def get_simulation_overview(db: Session = Depends(get_db)) -> ApiResponse[dict]:
    """获取监控页全量聚合数据（含状态快照、工艺换型规则、Agent 状态与日志及过渡模式标识）。"""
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
    """启动仿真并向在线前端推送状态帧。"""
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
    """单步推进仿真时钟并广播更新后的产线状态。"""
    state = runtime_bridge.step(db, until=payload.until, delta_minutes=payload.delta_minutes)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=state)


@router.post("/stop", response_model=ApiResponse[SimulationStateSchema])
async def stop_simulation(db: Session = Depends(get_db)) -> ApiResponse[SimulationStateSchema]:
    """暂停仿真运行并同步推送状态。"""
    state = runtime_bridge.stop(db)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=state)


@router.post("/reset", response_model=ApiResponse[SimulationStateSchema])
async def reset_simulation(db: Session = Depends(get_db)) -> ApiResponse[SimulationStateSchema]:
    """重置仿真时钟到 0.0 并重新加载 SQLite 基准状态。"""
    state = runtime_bridge.reset(db)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=state)


@ws_router.websocket("/ws/simulation")
async def simulation_websocket(websocket: WebSocket) -> None:
    """实时推送仿真快照、Agent 协商与扰动重调度通知；断线异常不崩溃仿真。"""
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
