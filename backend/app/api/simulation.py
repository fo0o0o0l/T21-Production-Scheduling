"""数字孪生仿真控制 HTTP REST 路由与 WebSocket 实时态势推送接口（成员 E 负责）。

【模块定位与路由分离设计】
- 本文件同时暴露两个 `APIRouter`：
  1. `router`（前缀 `/api/v1/simulation`）：供前端发起启动、单步推进、暂停、重置及拉取全量快照；
  2. `ws_router`（无前缀）：提供 WebSocket 端点 `/ws/simulation`，由 `app/main.py` 单独挂载到根路径，
     确保前端 `ws://127.0.0.1:8000/ws/simulation` 不会被误加 `/api/v1` 前缀。
- 当前底层统一委托 `runtime_bridge`（基于真实 SQLite 数据运行的过渡适配器，`data_mode="adapter_preview"`），
  待成员 B 交付独立离散事件仿真器后，只需替换此处调用目标，所有接口与参数契约保持 100% 不变。

【调用方】`app/main.py`（自动挂载）；前端 `src/api/t21Api.js` 与 `src/api/wsClient.js`。
"""

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.api._runtime_bridge import runtime_bridge, ws_manager
from app.database.repositories import AgentEventRepository, ResourceRepository
from app.database.session import SessionLocal, get_db
from app.schemas import ApiResponse, SimulationStateSchema

# HTTP REST 路由与 WebSocket 路由拆开定义，避免 WS 路径受到 prefix="/api/v1/simulation" 影响
router = APIRouter(prefix="/api/v1/simulation", tags=["simulation"])
ws_router = APIRouter(tags=["websocket"])


class SimulationStartRequest(BaseModel):
    """启动或预跑数字孪生仿真的请求体契约。

    【给谁用】`POST /api/v1/simulation/start`。
    """

    # 仿真随机数种子（默认 42，与基准算例对齐）
    seed: int = 42
    # 若大于 0，启动的同时顺便推进一段仿真分钟数；0.0 表示仅切换至 running 状态并对齐基准调度方案
    step_minutes: float = Field(default=0.0, ge=0.0)


class SimulationStepRequest(BaseModel):
    """手动推进仿真逻辑时钟的请求体契约（支持“步进固定分钟”与“快进到指定目标时刻”两种模式）。

    【给谁用】`POST /api/v1/simulation/step`。
    """

    # 可选目标仿真绝对时刻（例如直接快进到 t=90.0，不能倒流回当前时钟之前）
    until: float | None = Field(default=None, ge=0.0)
    # 若未指定 `until`，则按当前仿真时钟累加 delta_minutes 分钟（默认每次前进 15 分钟）
    delta_minutes: float = Field(default=15.0, gt=0.0)


@router.get("/state", response_model=ApiResponse[SimulationStateSchema])
def get_simulation_state(db: Session = Depends(get_db)) -> ApiResponse[SimulationStateSchema]:
    """只读获取当前数字孪生仿真状态快照（含仿真时钟、设备、订单、任务、物料与人员）。

    【调用方】前端定时兜底刷新、集成测试校验推进结果。
    """
    state = runtime_bridge.ensure_state(db)
    return ApiResponse(code=0, message="success", data=state)


@router.get("/overview", response_model=ApiResponse[dict])
def get_simulation_overview(db: Session = Depends(get_db)) -> ApiResponse[dict]:
    """聚合全系统首屏与全局联动所需数据的“一站式总览接口”。

    【为什么单独设计 overview 聚合接口？】
    前端进入任意监控页或刷新页面时，只需要发这 1 次 HTTP 请求，就能同时拿到：
    - `data_mode`: 当前运行模式标识（`"adapter_preview"`，前端据此显示过渡模式徽章）；
    - `running`: 仿真运行/暂停开关；
    - `state` & `resources`: 产线最新实时状态与静态工艺/换型配置；
    - `latest_schedule`: 最新甘特图调度方案；
    - `agent_statuses` & `agent_messages`: 多智能体卡片状态与合同网协商日志（优先读数据库历史消息）。
    【调用方】前端 `src/stores/systemStore.js` 的 `fetchOverview()`。
    """
    # 步骤 1：保证内存仿真上下文已从 SQLite 初始化就绪
    state = runtime_bridge.ensure_state(db)
    # 步骤 2：加载当前时刻完整资源快照与数据库持久化的 Agent 协商消息
    resources = ResourceRepository.load_resource_snapshot(db, current_time=state.simulation_time)
    db_msgs = AgentEventRepository.list_messages(db, limit=100)
    messages = db_msgs or runtime_bridge.agent_messages
    # 步骤 3：组装统一响应包装返回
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
    """启动数字孪生仿真运行，若尚未生成初始方案则自动运行 GA 排程，并通过 WebSocket 广播最新帧。

    【调用方】前端 `LineMonitorView.vue` / `MainLayout.vue`「启动仿真」按钮。
    """
    state = runtime_bridge.start(db, step_minutes=payload.step_minutes)
    # 通过 WebSocket 通知所有已打开页面实时刷新仿真时钟与设备灯状态
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=state)


@router.post("/step", response_model=ApiResponse[SimulationStateSchema])
async def step_simulation(
    payload: SimulationStepRequest = SimulationStepRequest(),
    db: Session = Depends(get_db),
) -> ApiResponse[SimulationStateSchema]:
    """将仿真逻辑时钟向前推进指定步长（或推进至 `until` 目标时刻），同步推进任务状态、扣料与设备状态。

    【调用方】前端「步进 +15 分钟」控制按钮与自动化推进循环。
    """
    state = runtime_bridge.step(db, until=payload.until, delta_minutes=payload.delta_minutes)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=state)


@router.post("/stop", response_model=ApiResponse[SimulationStateSchema])
async def stop_simulation(db: Session = Depends(get_db)) -> ApiResponse[SimulationStateSchema]:
    """暂停数字孪生仿真运行，保持当前仿真时钟与现场任务状态冻结不动，并推送最新帧给前端。

    【调用方】前端「停止/暂停」按钮。
    """
    state = runtime_bridge.stop(db)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=state)


@router.post("/reset", response_model=ApiResponse[SimulationStateSchema])
async def reset_simulation(db: Session = Depends(get_db)) -> ApiResponse[SimulationStateSchema]:
    """将仿真时钟清零（`t=0.0`），清空临时事件账本并重新从 SQLite 加载当前订单与资源快照。

    【调用方】前端「重置仿真」按钮、演示前快速复位现场。
    """
    state = runtime_bridge.reset(db)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=state)


@router.post("/factory-reset", response_model=ApiResponse[SimulationStateSchema])
async def factory_reset_simulation(db: Session = Depends(get_db)) -> ApiResponse[SimulationStateSchema]:
    """一键恢复出厂基准数据：清空新增订单、历史方案、事件、协同日志与实验结果，重建初始 15 订单产线。

    【调用方】前端顶栏「恢复初始数据」按钮。
    """
    state = runtime_bridge.factory_reset(db)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="已恢复初始基准数据", data=state)


@ws_router.websocket("/ws/simulation")
async def simulation_websocket(websocket: WebSocket) -> None:
    """数字孪生 WebSocket 实时双工通信通道（挂载于根路径 `/ws/simulation`）。

    【连接生命周期与防坑设计】
    1. 建连即推送：收到前端连接后立即调用 `ws_manager.connect`，并立刻查库发送一帧最新 `state_update`，
       这样前端无需等待下次点击操作，连上 WebSocket 瞬间就能点亮“实时连接中”指示灯并同步状态；
    2. 手动独立管理会话：注意 WebSocket 是长连接协程，不能使用 FastAPI 的请求级 `Depends(get_db)`（否则连接期间一直占着连接不放），
       所以建连推首帧时使用短生命周期 `with SessionLocal() as db:`，发完立刻归还数据库会话；
    3. 心跳与安全清理：持续监听前端心跳文本 `"ping"` 返回 `"pong"`；一旦标签页关闭或网络断开，捕获异常并从连接池移除。

    【调用方】前端 `src/api/wsClient.js`、`tests/test_api.py`。
    """
    await ws_manager.connect(websocket)
    try:
        # 建连后立刻用短会话取一次当前状态作为首帧推给客户端
        with SessionLocal() as db:
            state = runtime_bridge.ensure_state(db)
            await websocket.send_json(
                {
                    "type": "state_update",
                    "simulation_time": state.simulation_time,
                    "data": state.model_dump(mode="json"),
                }
            )
        # 进入长连接监听循环，回应前端心跳探活包
        while True:
            msg = await websocket.receive_text()
            if msg == "ping":
                await websocket.send_json({"type": "pong", "simulation_time": runtime_bridge.simulation_time})
    except WebSocketDisconnect:
        # 客户端正常关闭连接时清理连接池引用
        ws_manager.disconnect(websocket)
    except Exception:
        # 兜底防止网络半开或解析异常导致死连接残留，确保下次 broadcast 不报错
        ws_manager.disconnect(websocket)
