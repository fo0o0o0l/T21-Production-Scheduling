"""智能调度运行、方案查询与 Pareto 前沿接口（成员 E 负责）。

调用方：app/main.py 自动挂载；前端调度控制台通过 /api/v1/scheduling/* 调用。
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
    """触发调度算法执行请求体。"""

    algorithm: AlgorithmType = AlgorithmType.GA_CONTRACT_NET
    seed: int = 42
    apply_to_simulation: bool = True
    config: dict = Field(default_factory=dict)


@router.post("/run", response_model=ApiResponse[ScheduleResultSchema])
async def run_scheduling(
    payload: ScheduleRunRequest = ScheduleRunRequest(),
    db: Session = Depends(get_db),
) -> ApiResponse[ScheduleResultSchema]:
    """执行指定调度算法，自动断言 10 项硬约束并下发孪生仿真。"""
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
    """获取当前最新生效调度方案（若暂无内存方案则读取数据库最近一条）。"""
    if runtime_bridge.latest_schedule is not None:
        return ApiResponse(code=0, message="success", data=runtime_bridge.latest_schedule)
    recent = ScheduleRepository.list_schedules(db, limit=1)
    return ApiResponse(code=0, message="success", data=recent[0] if recent else None)


@router.get("/{schedule_id}", response_model=ApiResponse[ScheduleResultSchema])
def get_schedule_detail(
    schedule_id: str,
    db: Session = Depends(get_db),
) -> ApiResponse[ScheduleResultSchema]:
    """按方案 ID 查询调度结果与任务甘特明细。"""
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
    """查询指定调度方案的多目标 Pareto 前沿点集。"""
    if runtime_bridge.latest_schedule and runtime_bridge.latest_schedule.schedule_id == schedule_id:
        return ApiResponse(code=0, message="success", data=runtime_bridge.latest_schedule.pareto_front)
    points = ScheduleRepository.get_pareto_front(db, schedule_id)
    if points is None:
        raise NotFoundError(f"调度方案 {schedule_id} 不存在")
    return ApiResponse(code=0, message="success", data=points)
