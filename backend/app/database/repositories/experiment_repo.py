"""对比实验结果数据仓储：批量写入与筛选 20+ 组对比实验指标。

调用方：app/services/experiment_service.py、app/api/_runtime_bridge.py、tests/test_repositories_and_app.py。
"""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.core.constants import AlgorithmType
from app.models import ExperimentResultModel
from app.schemas import ExperimentRecordSchema


class ExperimentRepository:
    """实验结果仓储类（管理 experiment_results 表）；给实验运行器、GET /api/v1/experiments/results 与测试调用。"""

    @staticmethod
    def save_record(db: Session, record: ExperimentRecordSchema) -> ExperimentRecordSchema:
        """保存单组实验指标（按 experiment_id + algorithm_name 幂等覆盖）；给单组实验入库调用。"""
        metrics_str = record.model_dump_json()
        row = db.scalar(
            select(ExperimentResultModel).where(
                ExperimentResultModel.experiment_id == record.experiment_id,
                ExperimentResultModel.algorithm_name == record.algorithm.value,
            )
        )
        if row is None:
            row = ExperimentResultModel(
                experiment_id=record.experiment_id,
                scenario=record.scenario,
                algorithm_name=record.algorithm.value,
                seed=record.seed,
                metrics_json=metrics_str,
                assert_passed=record.assert_passed,
            )
            db.add(row)
        else:
            row.scenario = record.scenario
            row.seed = record.seed
            row.metrics_json = metrics_str
            row.assert_passed = record.assert_passed
        db.commit()
        return record

    @staticmethod
    def save_records_bulk(db: Session, records: list[ExperimentRecordSchema]) -> int:
        """批量写入多组 FIFO/GA 对照实验结果；给 _runtime_bridge.run_experiments 调用。"""
        for rec in records:
            metrics_str = rec.model_dump_json()
            row = db.scalar(
                select(ExperimentResultModel).where(
                    ExperimentResultModel.experiment_id == rec.experiment_id,
                    ExperimentResultModel.algorithm_name == rec.algorithm.value,
                )
            )
            if row is None:
                db.add(
                    ExperimentResultModel(
                        experiment_id=rec.experiment_id,
                        scenario=rec.scenario,
                        algorithm_name=rec.algorithm.value,
                        seed=rec.seed,
                        metrics_json=metrics_str,
                        assert_passed=rec.assert_passed,
                    )
                )
            else:
                row.scenario = rec.scenario
                row.seed = rec.seed
                row.metrics_json = metrics_str
                row.assert_passed = rec.assert_passed
        db.commit()
        return len(records)

    @staticmethod
    def list_records(
        db: Session,
        scenario: str | None = None,
        algorithm: AlgorithmType | None = None,
    ) -> list[ExperimentRecordSchema]:
        """按实验编号升序查询实验结果（支持场景与算法过滤）；给 GET /api/v1/experiments/results 调用。"""
        stmt = select(ExperimentResultModel).order_by(
            ExperimentResultModel.experiment_id.asc(),
            ExperimentResultModel.algorithm_name.asc(),
        )
        if scenario is not None:
            stmt = stmt.where(ExperimentResultModel.scenario == scenario)
        if algorithm is not None:
            stmt = stmt.where(ExperimentResultModel.algorithm_name == algorithm.value)

        rows = db.scalars(stmt).all()
        return [ExperimentRecordSchema.model_validate_json(r.metrics_json) for r in rows]

    @staticmethod
    def clear_all(db: Session) -> int:
        """清空全部实验记录，便于重跑实验前清理旧数据；给测试与重置脚本调用。"""
        result = db.execute(delete(ExperimentResultModel))
        db.commit()
        return int(result.rowcount or 0)
