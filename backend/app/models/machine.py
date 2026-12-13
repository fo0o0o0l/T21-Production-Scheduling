"""设备与设备-工序能力映射 ORM 模型（machines / machine_processes）。

调用方：app/database/repositories/resource_repo.py、scripts/init_database.py。
"""

from sqlalchemy import Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.core.constants import MachineStatus
from app.models.base import Base, TimestampMixin


class MachineModel(TimestampMixin, Base):
    """设备主表（machines）：存设备基础状态与不可用时间窗 JSON；给 ResourceRepository 与 init_database.py 使用。"""

    __tablename__ = "machines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    machine_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    machine_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=MachineStatus.IDLE.value, nullable=False)
    available_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    current_product_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    current_task_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    unavailable_windows_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)


class MachineProcessModel(TimestampMixin, Base):
    """设备-工序能力映射表（machine_processes）：记录设备兼容工序及单件工时，级联删除且联合唯一；给 ResourceRepository 使用。"""

    __tablename__ = "machine_processes"
    __table_args__ = (UniqueConstraint("machine_id", "process_id", name="uq_machine_process"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    machine_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("machines.machine_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    process_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("processes.process_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    unit_processing_time: Mapped[float] = mapped_column(Float, nullable=False)
