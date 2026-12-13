"""对比实验执行与结果查询接口（成员 E 负责）。

调用方：app/main.py 自动挂载；前端实验分析页面通过 /api/v1/experiments/* 调用。
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.api._runtime_bridge import runtime_bridge
from app.core.constants import AlgorithmType
from app.database.repositories import ExperimentRepository
from app.database.session import get_db
from app.schemas import ApiResponse, ExperimentRecordSchema

router = APIRouter(prefix="/api/v1/experiments", tags=["experiments"])


class ExperimentRunRequest(BaseModel):
    """触发批量对照实验请求体；给 POST /api/v1/experiments/run 解析实验组号与种子使用。"""

    experiment_ids: list[str] | None = Field(default=None, description="指定实验组 ID 列表，为空运行默认全套")
    seed: int = 42


@router.post("/run", response_model=ApiResponse[list[ExperimentRecordSchema]])
def run_experiments(
    payload: ExperimentRunRequest = ExperimentRunRequest(),
    db: Session = Depends(get_db),
) -> ApiResponse[list[ExperimentRecordSchema]]:
    """运行 FIFO vs GA+合同网对照实验并落库；给前端 ExperimentsView「运行对比实验」按钮调用。"""
    records = runtime_bridge.run_experiments(
        db,
        experiment_ids=payload.experiment_ids,
        seed=payload.seed,
    )
    return ApiResponse(code=0, message="success", data=records)


@router.get("/results", response_model=ApiResponse[list[ExperimentRecordSchema]])
def list_experiment_results(
    scenario: str | None = Query(default=None),
    algorithm: AlgorithmType | None = Query(default=None),
    db: Session = Depends(get_db),
) -> ApiResponse[list[ExperimentRecordSchema]]:
    """查询持久化实验汇总明细（支持按场景与算法筛选）；给前端 ExperimentsView 页面加载调用。"""
    records = ExperimentRepository.list_records(db, scenario=scenario, algorithm=algorithm)
    return ApiResponse(code=0, message="success", data=records)
