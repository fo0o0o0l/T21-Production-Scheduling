"""生产任务、调度方案主表与历史甘特明细 ORM 模型（映射 `production_tasks` / `schedule_plans` / `schedule_details`）。

【架构说明】
这是整个调度模块的核心三表：
- `production_tasks`：实时反映“当前每道工序处于什么状态（WAITING/RUNNING/COMPLETED）”；
- `schedule_plans`：记录“历史上或当前生成过的每一版排程方案元信息与多目标指标”；
- `schedule_details`：保存“某一版 `schedule_id` 下所有甘特条当时分配的机台和起止时间”，保证历史回放与重调度 Diff 对比不会互相覆盖。
【调用方】`app/database/repositories/schedule_repo.py`。
"""

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.core.constants import TaskStatus
from app.models.base import Base, TimestampMixin


class ProductionTaskModel(TimestampMixin, Base):
    """生产任务实时状态表（`production_tasks`）：以订单×工序为粒度跟踪最新排程指派与仿真执行状态。

    【外键规则】
    - `order_id -> orders.order_id (CASCADE)`：删除订单时自动清理其名下所有工序任务；
    - `process_id -> processes.process_id (RESTRICT)`：已有任务引用的标准工序不可误删。
    """

    __tablename__ = "production_tasks"

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 任务全局唯一编号（常规命名格式 `<order_id>-S<sequence_no>`，如 `O001-S1`）
    task_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    # 所属生产订单号
    order_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("orders.order_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # 产品型号（冗余存储减少联表）
    product_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # 工序编号（如 P001）
    process_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("processes.process_id", ondelete="RESTRICT"),
        nullable=False,
    )
    # 工艺路线序号（1, 2, 3...）
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    # 指派的机台编号（如 M001，尚未排产前为 NULL）
    machine_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # 指派的操作工人 ID 列表 JSON（如 `["W001", "W002"]`）
    worker_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    # 本次上机前的序列相关换模时间（分钟，不切换产品时为 0.0）
    setup_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # 纯加工工时（分钟，不包含 setup_time）
    processing_time: Mapped[float] = mapped_column(Float, nullable=False)
    # 计划加工开始仿真时刻（分钟，未排产前为 NULL；含换型，设备从该时刻起先换型再加工）
    start_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 计划加工完成仿真时刻（分钟，等于 start_time + setup_time + processing_time）
    end_time: Mapped[float | None] = mapped_column(Float, nullable=True)
    # 当前任务状态（WAITING / SCHEDULED / RUNNING / COMPLETED / INTERRUPTED 等）
    status: Mapped[str] = mapped_column(String(32), default=TaskStatus.WAITING.value, nullable=False)


class SchedulePlanModel(TimestampMixin, Base):
    """调度方案主表（`schedule_plans`）：每次点击“生成调度”或“重调度”产生一条不可变方案版本元记录。

    【给谁用】`ScheduleRepository.save_schedule` / `list_schedules` / `get_pareto_front`。
    """

    __tablename__ = "schedule_plans"

    # 自增主键（倒序排列即按生成时间由新到旧）
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 方案唯一版本标识（如 `SCH-20261213-001` 或 `SCH-FIFO-...`）
    schedule_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    # 生成该方案使用的调度算法名称（对应 AlgorithmType 枚举值）
    algorithm_name: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    # 方案是否满足业务可行性（未违反硬约束）
    feasible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # C01~C10 全套硬约束断言是否全部通过（论文与验收核心凭证）
    assert_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # 多目标评价指标 JSON（makespan, total_tardiness, machine_utilization, changeover_count 等）
    objective_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    # 多目标非支配 Pareto 前沿解集 JSON 列表（供前端绘制帕累托权衡散点图与点击切方案）
    pareto_front_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    # 本次求解或重调度的真实 CPU 墙钟耗时（单位：秒，重调度验收要求 < 5.0 秒）
    runtime_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class ScheduleDetailModel(TimestampMixin, Base):
    """调度方案甘特图明细快照表（`schedule_details`）：按 `schedule_id` 保存每一版方案的完整排班历史。

    【为什么不能省掉这张表只靠 `production_tasks`？】
    如果不存明细快照，一旦发生重调度，`production_tasks` 里的 `machine_id` 和 `start_time` 就会被新方案覆盖，
    前端“重调度前后 Diff 对比面板”就再也查不到重调度之前的原计划排班情况了！
    """

    __tablename__ = "schedule_details"

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 外键关联方案主表 schedule_plans.schedule_id（方案删除时级联清空明细）
    schedule_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("schedule_plans.schedule_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # 对应任务编号
    task_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    # 在该版方案中分派的设备编号
    machine_id: Mapped[str] = mapped_column(String(32), nullable=False)
    # 在该版方案中指派的工人 ID 列表 JSON
    worker_ids_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    # 在该版方案中产生的换模耗时（分钟）
    setup_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # 在该版方案中的计划开工时刻（分钟，含换型的总起点）
    start_time: Mapped[float] = mapped_column(Float, nullable=False)
    # 在该版方案中的计划完工时刻（分钟，= start_time + setup_time + processing_time）
    end_time: Mapped[float] = mapped_column(Float, nullable=False)
