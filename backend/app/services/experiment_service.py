"""批量对照实验执行与绩效指标统计查询编排服务（Service Layer）。

【模块定位】
- 本模块位于 `api/experiments.py` 与成员 D 批量实验运行器、仓储层之间，
  负责按统一基准库数据触发同种子对照实验（FIFO vs GA_CONTRACT_NET）并查询已持久化的历史实验台账。

【调用方】`app/api/experiments.py`、`tests/test_services_layer.py`。
"""

from __future__ import annotations

from sqlalchemy.orm import Session
from app.core.constants import AlgorithmType
from app.database.repositories import ExperimentRepository
from app.schemas import ExperimentRecordSchema
from app.services.runtime_context import runtime_bridge


class ExperimentService:
    """多场景对比实验运行与明细查询编排服务类。"""

    @staticmethod
    def run_experiments(
        db: Session,
        experiment_ids: list[str] | None = None,
        seed: int = 42,
    ) -> list[ExperimentRecordSchema]:
        """运行批量对照实验、计算相对提升指标并持久化写入 SQLite。

        【调用方】`POST /api/v1/experiments/run`。
        """
        return runtime_bridge.run_experiments(
            db,
            experiment_ids=experiment_ids,
            seed=seed,
        )

    @staticmethod
    def list_results(
        db: Session,
        scenario: str | None = None,
        algorithm: AlgorithmType | None = None,
    ) -> list[ExperimentRecordSchema]:
        """检索已持久化的对比实验结果记录，支持按扰动场景或算法类型筛选。

        【调用方】`GET /api/v1/experiments/results`。
        """
        return ExperimentRepository.list_records(db, scenario=scenario, algorithm=algorithm)
