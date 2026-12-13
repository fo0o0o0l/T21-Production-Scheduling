"""多 Agent 通信消息持久化 ORM 模型（映射 agent_messages 表）。

调用方：app/database/repositories/agent_event_repo.py。
"""

from sqlalchemy import Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin


class AgentMessageModel(TimestampMixin, Base):
    """Agent 协商消息表（agent_messages）：持久化合同网发送方、接收方、原语与载荷 JSON；给 AgentEventRepository 使用。"""

    __tablename__ = "agent_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    sender: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    receiver: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    message_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    simulation_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
