"""仿真扰动事件持久化 ORM 模型（映射数据库 `simulation_events` 表）。

【调用方】`app/database/repositories/agent_event_repo.py`。
"""

from sqlalchemy import Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.constants import EventStatus
from app.models.base import Base, TimestampMixin


class SimulationEventModel(TimestampMixin, Base):
    """动态扰动事件记录表（`simulation_events`）：持久化工单插单、设备故障、物料短缺三类突发事件及其响应速度。

    【给谁用】`AgentEventRepository.save_event` / `update_event_result` / `list_events`。
    """

    __tablename__ = "simulation_events"

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 扰动事件唯一编码（如 `EVT-001` 或 `EVT-ABC123`）
    event_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    # 事件分类（NEW_ORDER / MACHINE_FAILURE / MATERIAL_SHORTAGE）
    event_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    # 扰动在仿真世界发生的时刻（单位：仿真分钟）
    event_time: Mapped[float] = mapped_column(Float, nullable=False)
    # 事件异构参数载荷 JSON（故障含 machine_id/duration；插单含 product_type/quantity/due_time；缺料含 material_id/shortage_qty 等）
    payload_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    # 系统捕捉事件并完成局部重调度的实际墙钟耗时（单位：秒，用于验证 < 5 秒实时响应指标）
    reschedule_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # 事件当前处理状态（PENDING / PROCESSED / FAILED）
    status: Mapped[str] = mapped_column(String(32), default=EventStatus.PENDING.value, nullable=False)
