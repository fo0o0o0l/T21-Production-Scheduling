"""产线人员资源 ORM 模型（映射数据库 `workers` 表）。

【调用方】`app/database/repositories/resource_repo.py`、`scripts/init_database.py`。
"""

from sqlalchemy import Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.constants import WorkerStatus
from app.models.base import Base, TimestampMixin


class WorkerModel(TimestampMixin, Base):
    """产线操作工人与技师表（`workers`）：存储人员持证技能集合、在岗状态与最早空闲时刻（C06 约束依据）。

    【给谁用】`ResourceRepository.list_workers`、`init_database.py`、调度器工位派人逻辑。
    """

    __tablename__ = "workers"

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 人员业务编号（如 W001~W006），全局唯一
    worker_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    # 工人姓名（用于前端人员台账与甘特图悬浮提示展示）
    worker_name: Mapped[str] = mapped_column(String(64), nullable=False)
    # 持证技能标签数组 JSON（如 `["CNC", "ASSEMBLY"]`），多技能交叉持证可支援多类工序
    skill_types_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    # 当前出勤状态（对应 WorkerStatus 枚举：IDLE / BUSY / OFF_DUTY）
    status: Mapped[str] = mapped_column(String(32), default=WorkerStatus.IDLE.value, nullable=False)
    # 工人下次可用仿真时刻（单位：分钟），初始为 0.0
    available_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
