"""仿真扰动事件持久化 ORM 模型（映射 simulation_events 表）。

调用方：app/database/repositories/agent_event_repo.py。
"""

from sqlalchemy import Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.constants import EventStatus
from app.models.base import Base, TimestampMixin


class SimulationEventModel(TimestampMixin, Base):
    """扰动事件表（simulation_events）：持久化三类扰动载荷 JSON、处理状态及重调度墙钟耗时；给 AgentEventRepository 使用。"""

    __tablename__ = "simulation_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    event_time: Mapped[float] = mapped_column(Float, nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    reschedule_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=EventStatus.PENDING.value, nullable=False)
