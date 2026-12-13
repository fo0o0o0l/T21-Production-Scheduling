"""产线设备与设备工序能力映射 ORM 模型（映射 `machines` 与 `machine_processes` 两张表）。

【表结构设计说明】
因为一台设备可以胜任多道工序、同一道工序也能由多台兼容设备加工（柔性作业车间 FJSP 特性），
属于典型的“多对多带属性（单件加工工时）”关系，因此拆成设备主表 + 设备工序能力映射表。
【调用方】`app/database/repositories/resource_repo.py`、`scripts/init_database.py`。
"""

from sqlalchemy import Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.core.constants import MachineStatus
from app.models.base import Base, TimestampMixin


class MachineModel(TimestampMixin, Base):
    """设备主表（`machines`）：存储 8 台物理加工设备的实时状态、当前产品及不可用时间窗。

    【给谁用】`ResourceRepository.list_machines` / `update_machine_state`、`init_database.py`。
    """

    __tablename__ = "machines"

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 设备业务编号（如 M001~M008），全局唯一，被 machine_processes 外键引用
    machine_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    # 设备型号类别描述（如 CNC_MILL / ASSEMBLY / LASER_CUT）
    machine_type: Mapped[str] = mapped_column(String(64), nullable=False)
    # 设备当前运行状态（IDLE / BUSY / DOWN / MAINTENANCE）
    status: Mapped[str] = mapped_column(String(32), default=MachineStatus.IDLE.value, nullable=False)
    # 设备最早释放可用仿真时刻（单位：分钟），刚初始化为 0.0
    available_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # 当前工装夹具所在的产品型号（用于判断下一道任务切换产品是否触发 C04 换模准备时间）
    current_product_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 当前正在机台上加工的任务编号（空闲时为 NULL）
    current_task_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 不可用时间窗口列表 JSON（格式 `[{"start": 100.0, "end": 130.0, "reason": "..."}]`），含计划维护与突发故障停机窗（C08 约束依据）
    unavailable_windows_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)


class MachineProcessModel(TimestampMixin, Base):
    """设备-工序能力映射表（`machine_processes`）：定义柔性制造能力矩阵（C02 约束依据）。

    【关键约束说明】
    1. `UniqueConstraint("machine_id", "process_id")`：防止同一台设备对同一道工序重复录入两条工时记录；
    2. `ondelete="CASCADE"`：若删除某台设备或某个工序定义，对应的能力映射自动级联清理，避免产生孤立脏行。
    """

    __tablename__ = "machine_processes"
    __table_args__ = (UniqueConstraint("machine_id", "process_id", name="uq_machine_process"),)

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 外键关联设备主表 machines.machine_id（设备删除时级联删能力行）
    machine_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("machines.machine_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # 外键关联工序字典表 processes.process_id（工序删除时级联删能力行）
    process_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("processes.process_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # 该设备加工单件产品所需工时（单位：分钟/件），整批加工时间 = unit_processing_time * order.quantity
    unit_processing_time: Mapped[float] = mapped_column(Float, nullable=False)
