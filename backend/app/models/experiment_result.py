"""对比实验结果持久化 ORM 模型（映射 experiment_results 表）。

调用方：app/database/repositories/experiment_repo.py。
"""

from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin


class ExperimentResultModel(TimestampMixin, Base):
    """对比实验结果表（experiment_results）：持久化 20+ 组对照实验完整指标 JSON 与断言结果；给 ExperimentRepository 使用。"""

    __tablename__ = "experiment_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    experiment_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    scenario: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    algorithm_name: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    assert_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
