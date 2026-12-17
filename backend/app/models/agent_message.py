"""多 Agent 通信消息持久化 ORM 模型（映射数据库 `agent_messages` 表）。

【调用方】`app/database/repositories/agent_event_repo.py`。
"""

from sqlalchemy import Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin


class AgentMessageModel(TimestampMixin, Base):
    """多智能体合同网交互日志表（`agent_messages`）：留存各 Agent 之间招标、报价、中标确认的全程通信记录。

    【给谁用】`AgentEventRepository.save_message` / `save_messages_bulk` / `list_messages`。
    """

    __tablename__ = "agent_messages"

    # 自增主键（同时决定消息时间线展示的先后插入顺序）
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 消息全局唯一标识（如 `MSG-0001`）
    message_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    # 发送方 Agent ID（如 `AGENT_SCHEDULER`、`AGENT_DEVICE_M001`、`AGENT_MATERIAL`）
    sender: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    # 接收方 Agent ID（或广播对象）
    receiver: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    # 合同网协议原语（CFP / PROPOSE / ACCEPT / REJECT / INFORM / FAILURE）
    message_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    # 所属调度轮次 ID（对应 schedule_plans.schedule_id；同一轮 CFP/PROPOSE/ACCEPT 报文共享该值）
    schedule_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    # 关联的任务编号（如 `O001-S1`；全局通知类消息可为 NULL）
    task_id: Mapped[str | None] = mapped_column(String(32), index=True, nullable=True)
    # 协商上下文载荷 JSON（包含报价的预计完工时间、换模代价或拒标理由等细节）
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    # 该条消息发生时的仿真逻辑时钟（单位：分钟）
    simulation_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
