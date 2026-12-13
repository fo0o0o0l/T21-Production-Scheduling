"""生产任务、调度方案主表与甘特明细 ORM 模型（production_tasks / schedule_plans / schedule_details）。

调用方：app/database/repositories/schedule_repo.py。
"""

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.constants import TaskStatus
from app.models.base import Base, TimestampMixin


class ProductionTaskModel(TimestampMixin, Base):
    """生产任务表（production_tasks）。"""

    __tablename__ = "production_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    order_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("orders.order_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    product_type: Mapped[str] = mapped_column(String(32), nullable=False)
    process_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("processes.process_id", ondelete="RESTRICT"),
        nullable=False,
    )
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    machine_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    worker_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    setup_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    processing_time: Mapped[float] = mapped_column(Float, nullable=False)
    start_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    end_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default=TaskStatus.WAITING.value, nullable=False)


class SchedulePlanModel(TimestampMixin, Base):
    """调度方案主表（schedule_plans）。"""

    __tablename__ = "schedule_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    schedule_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    algorithm_name: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    feasible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    assert_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    objective_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    pareto_front_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    runtime_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class ScheduleDetailModel(TimestampMixin, Base):
    """调度方案甘特明细表（schedule_details）。"""

    __tablename__ = "schedule_details"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    schedule_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("schedule_plans.schedule_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    task_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    machine_id: Mapped[str] = mapped_column(String(32), nullable=False)
    worker_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    setup_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    start_time: Mapped[float] = mapped_column(Float, nullable=False)
    end_time: Mapped[float] = mapped_column(Float, nullable=False)
