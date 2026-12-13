"""对比实验结果持久化 ORM 模型。"""

from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin


class ExperimentResultModel(TimestampMixin, Base):
    """20+ 组对比实验结果表（experiment_results）。"""

    __tablename__ = "experiment_results"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    experiment_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    scenario: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    algorithm_name: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    assert_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
