"""对比实验结果数据仓储：批量写入与筛选 20+ 组对比实验指标。

调用方：app/services/experiment_service.py、app/api/_runtime_bridge.py、tests/test_repositories_and_app.py。
"""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.core.constants import AlgorithmType
from app.models import ExperimentResultModel
from app.schemas import ExperimentRecordSchema


class ExperimentRepository:
    """管理 20+ 组对比实验结果的持久化与检索。"""

    @staticmethod
    def save_record(db: Session, record: ExperimentRecordSchema) -> ExperimentRecordSchema:
        """保存单组算法实验结果（同 experiment_id + algorithm_name 时覆盖更新）。"""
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
        """批量写入实验结果记录，返回写入数量。"""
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
        """按实验编号顺序查询实验记录，支持按场景与算法筛选。"""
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
        """清空实验结果表，返回删除行数。"""
        result = db.execute(delete(ExperimentResultModel))
        db.commit()
        return int(result.rowcount or 0)
