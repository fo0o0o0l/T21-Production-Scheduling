"""多算法批量对比实验运行与结果分析查询接口（成员 E 负责）。

【模块定位】
用于一键执行论文/答辩必需的多场景批量对照实验（在正常基准、紧急插单、设备故障、物料短缺、复合扰动等场景下，
对比基线算法 `FIFO` 与智能协同算法 `GA_CONTRACT_NET` 的按期交付率、设备利用率、换型次数、Makespan 及重调度耗时），
并将结果结构化存入 `experiment_results` 表供前端渲染统计图表。

【调用方】`app/main.py` 自动挂载；前端 `ExperimentsView.vue` 与 `src/api/t21Api.js`。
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
    """前端触发运行批量对照实验的请求体参数。

    【参数说明】
    - `experiment_ids`：可选只跑指定的几组实验 ID（如 `["EXP001", "EXP002"]`），传 `None` 或不传则运行默认全套 10 场景 × 2 算法 = 20 组实验；
    - `seed`：基准随机种子，每组实验在此基础上偏移以覆盖多种随机订单分布。
    """

    experiment_ids: list[str] | None = Field(default=None, description="指定实验组 ID 列表，为空运行默认全套")
    seed: int = 42


@router.post("/run", response_model=ApiResponse[list[ExperimentRecordSchema]])
def run_experiments(
    payload: ExperimentRunRequest = ExperimentRunRequest(),
    db: Session = Depends(get_db),
) -> ApiResponse[list[ExperimentRecordSchema]]:
    """执行 FIFO vs GA+合同网对照实验、校验每组硬约束断言、计算相对提升（% 与 pp）并持久化入库。

    【调用方】前端 `ExperimentsView.vue`「运行批量对比实验」按钮及 `tests/test_api.py`。
    """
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
    """从 SQLite 查询已保存的对比实验结果列表，支持按场景（如 `machine_failure`）或算法类型过滤。

    【调用方】前端 `ExperimentsView.vue` 页面初始化加载与条件筛选切换。
    """
    records = ExperimentRepository.list_records(db, scenario=scenario, algorithm=algorithm)
    return ApiResponse(code=0, message="success", data=records)
