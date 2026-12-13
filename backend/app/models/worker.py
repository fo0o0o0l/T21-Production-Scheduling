"""人员资源 ORM 模型（映射 workers 表）。

调用方：app/database/repositories/resource_repo.py、scripts/init_database.py。
"""

from sqlalchemy import Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.constants import WorkerStatus
from app.models.base import Base, TimestampMixin


class WorkerModel(TimestampMixin, Base):
    """产线人员资源表（workers）：存储人员技能列表 JSON 与状态；给 ResourceRepository 与 init_database.py 使用。"""

    __tablename__ = "workers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    worker_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    worker_name: Mapped[str] = mapped_column(String(64), nullable=False)
    skill_types_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=WorkerStatus.IDLE.value, nullable=False)
    available_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
