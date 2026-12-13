"""智能排程触发、历史方案检索与多目标 Pareto 前沿查询接口（成员 E 负责）。

【模块定位】
- 本文件负责把前后端的排产请求转化为调度求解，并返回含甘特图任务、多目标 KPI 指标、C01~C10 硬约束断言结果
  与 Pareto 权衡前沿在内的完整 `ScheduleResultSchema`。
- 路由排序注意事项：静态路径 `/latest` 必须注册在动态路径参数 `/{schedule_id}` **之前**，
  否则 FastAPI 会把 `"latest"` 当成 `schedule_id` 参数去数据库查询导致报 404！

【调用方】`app/main.py` 自动挂载；前端 `SchedulingConsoleView.vue` 与 `src/api/t21Api.js` 调用。
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.api._runtime_bridge import runtime_bridge, ws_manager
from app.core.constants import AlgorithmType
from app.core.exceptions import NotFoundError
from app.database.repositories import ScheduleRepository
from app.database.session import get_db
from app.schemas import ApiResponse, ParetoPointSchema, ScheduleResultSchema

router = APIRouter(prefix="/api/v1/scheduling", tags=["scheduling"])


class ScheduleRunRequest(BaseModel):
    """前端手动或自动触发一轮排产求解的请求体结构。

    【给谁用】`POST /api/v1/scheduling/run`。
    """

    # 选择求解算法（默认 GA_CONTRACT_NET；也支持 FIFO、HEURISTIC、NSGA2 对照）
    algorithm: AlgorithmType = AlgorithmType.GA_CONTRACT_NET
    # 随机种子（保证算法迭代过程与 Pareto 采样的可复现性）
    seed: int = 42
    # 是否将该次求出的方案立即同步下发应用到内存仿真状态中（True 则甘特图与模拟产线立即同步生效）
    apply_to_simulation: bool = True
    # 扩展算法超参数字典（预留给成员 D 传种群规模/迭代代数，目前过渡模式透传兼容）
    config: dict = Field(default_factory=dict)


@router.post("/run", response_model=ApiResponse[ScheduleResultSchema])
async def run_scheduling(
    payload: ScheduleRunRequest = ScheduleRunRequest(),
    db: Session = Depends(get_db),
) -> ApiResponse[ScheduleResultSchema]:
    """执行指定排程算法、自动运行 C01~C10 约束断言、落库并通过 WebSocket 通知所有前端视图刷新。

    【执行步骤】
    1. 委托 `runtime_bridge.run_schedule` 完成排程解码、Pareto 非支配解构建、硬约束断言及 SQLite 落库；
    2. 取最新数字孪生仿真状态，广播 `"state_update"` 消息让其他已开启的监控标签页自动联动更新；
    3. 返回包含 `schedule_id`、目标值、甘特图任务与 Pareto 前沿的完整结果。
    【调用方】前端调度控制台「生成并下发调度方案」按钮。
    """
    result = runtime_bridge.run_schedule(
        db,
        algorithm=payload.algorithm,
        seed=payload.seed,
        apply_to_simulation=payload.apply_to_simulation,
    )
    state = runtime_bridge.ensure_state(db)
    await ws_manager.broadcast_json(
        {"type": "state_update", "simulation_time": state.simulation_time, "data": state.model_dump(mode="json")}
    )
    return ApiResponse(code=0, message="success", data=result)


@router.get("/latest", response_model=ApiResponse[ScheduleResultSchema | None])
def get_latest_schedule(db: Session = Depends(get_db)) -> ApiResponse[ScheduleResultSchema | None]:
    """查询系统最近一次生成的调度方案（优先读内存缓存以保响应速度，缓存为空则回退查 SQLite 历史表）。

    【路径顺序坑】本路由必须写在 `/{schedule_id}` 之前，否则访问 `/latest` 会匹配到 `/{schedule_id}`！
    【调用方】前端首次加载恢复甘特图、自动化联调探测。
    """
    if runtime_bridge.latest_schedule is not None:
        return ApiResponse(code=0, message="success", data=runtime_bridge.latest_schedule)
    recent = ScheduleRepository.list_schedules(db, limit=1)
    return ApiResponse(code=0, message="success", data=recent[0] if recent else None)


@router.get("/{schedule_id}", response_model=ApiResponse[ScheduleResultSchema])
def get_schedule_detail(
    schedule_id: str,
    db: Session = Depends(get_db),
) -> ApiResponse[ScheduleResultSchema]:
    """按方案版本编号 `schedule_id` 精确检索某次历史调度方案的完整内容（若找不到抛 404）。

    【调用方】重调度历史追溯、接口自动化测试。
    """
    if runtime_bridge.latest_schedule and runtime_bridge.latest_schedule.schedule_id == schedule_id:
        return ApiResponse(code=0, message="success", data=runtime_bridge.latest_schedule)
    loaded = ScheduleRepository.get_schedule(db, schedule_id)
    if loaded is None:
        raise NotFoundError(f"调度方案 {schedule_id} 不存在")
    return ApiResponse(code=0, message="success", data=loaded)


@router.get("/{schedule_id}/pareto", response_model=ApiResponse[list[ParetoPointSchema]])
def get_schedule_pareto(
    schedule_id: str,
    db: Session = Depends(get_db),
) -> ApiResponse[list[ParetoPointSchema]]:
    """获取指定方案伴随生成的 Pareto 多目标非支配解集（包含每个散点各自的 KPI 与全套甘特图任务）。

    【调用方】前端 `ParetoChart.vue` 渲染多目标散点及交互式点选切换甘特图方案。
    """
    if runtime_bridge.latest_schedule and runtime_bridge.latest_schedule.schedule_id == schedule_id:
        return ApiResponse(code=0, message="success", data=runtime_bridge.latest_schedule.pareto_front)
    points = ScheduleRepository.get_pareto_front(db, schedule_id)
    if points is None:
        raise NotFoundError(f"调度方案 {schedule_id} 不存在")
    return ApiResponse(code=0, message="success", data=points)
