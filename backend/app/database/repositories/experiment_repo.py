"""算法对比实验结果数据访问仓储（Repository）：持久化并检索各场景下 FIFO / GA / 启发式对照实验指标。

【模块定位】
- 管理 `experiment_results` 表，以 `(experiment_id, algorithm_name)` 为联合唯一标识，
  支撑前端“对比实验分析”页面展示至少 20+ 组场景（正常基准、设备故障、插单、缺料、多扰动混合）的统计数据。
- 调用方：`app/api/_runtime_bridge.py`、`app/api/experiments.py`、后续 `app/experiments/` 与 `tests/test_repositories_and_app.py`。
"""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.core.constants import AlgorithmType
from app.models import ExperimentResultModel
from app.schemas import ExperimentRecordSchema


class ExperimentRepository:
    """实验结果仓储类。

    【给谁用】算法对比实验运行器、实验结果查询路由、单元测试。
    """

    @staticmethod
    def save_record(db: Session, record: ExperimentRecordSchema) -> ExperimentRecordSchema:
        """保存单组单算法的实验记录（若同 `experiment_id + algorithm` 已存在则幂等覆盖更新）。

        【调用方】单组实验脚本运行落库、仓储单元测试。
        """
        # 步骤 1：把强类型 ExperimentRecordSchema 整包序列化为 JSON（包含 objective_values 等嵌套指标）
        metrics_str = record.model_dump_json()
        # 步骤 2：按 (experiment_id, algorithm_name) 联合条件查重
        # 为什么需要两个条件一起查？因为同一个实验编号（如 EXP01）往往要分别跑 FIFO 和 GA_CONTRACT_NET 两条对比记录！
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
        """批量保存多组对比实验结果（单次 `commit()`，适合一次跑完 20+ 组场景后批量落库）。

        【调用方】`_runtime_bridge.run_experiments`、后续成员 D 批量实验脚本。
        【返回值】实际处理的记录条数。
        """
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
        """按实验编号、算法名升序检索对比实验结果，支持按场景与算法类型筛选。

        【调用方】`GET /api/v1/experiments/results`、前端对比实验图表与汇总表。
        """
        stmt = select(ExperimentResultModel).order_by(
            ExperimentResultModel.experiment_id.asc(),
            ExperimentResultModel.algorithm_name.asc(),
        )
        if scenario is not None:
            stmt = stmt.where(ExperimentResultModel.scenario == scenario)
        if algorithm is not None:
            stmt = stmt.where(ExperimentResultModel.algorithm_name == algorithm.value)

        rows = db.scalars(stmt).all()
        # 直接通过 Pydantic v2 原生 JSON 反序列化还原完整的 ExperimentRecordSchema
        return [ExperimentRecordSchema.model_validate_json(r.metrics_json) for r in rows]

    @staticmethod
    def clear_all(db: Session) -> int:
        """清空 `experiment_results` 表全部历史记录（返回删除行数）。

        【调用方】重跑全新实验批次前清理旧结果、单元测试。
        """
        result = db.execute(delete(ExperimentResultModel))
        db.commit()
        return int(result.rowcount or 0)
