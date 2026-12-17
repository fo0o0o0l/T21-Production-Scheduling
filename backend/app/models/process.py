"""基础工序字典、产品工艺路线与换型矩阵 ORM 模型（映射 `processes` / `product_routes` / `changeover_rules`）。

【调用方】`app/database/repositories/resource_repo.py`、`scripts/init_database.py`。
"""

from sqlalchemy import Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin


class ProcessModel(TimestampMixin, Base):
    """基础工序字典表（`processes`）：定义产线标准工步分类（如 `P001` 粗加工、`P002` 精加工、`P003` 质检装配）。

    【给谁用】被 `machine_processes`、`product_routes`、`production_tasks` 共同外键引用，是工艺名称的标准来源。
    """

    __tablename__ = "processes"

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 工序标准编号（如 P001~P003），全局唯一
    process_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    # 工序中文展示名称（供前端甘特图悬浮提示与资源页显示）
    process_name: Mapped[str] = mapped_column(String(64), nullable=False)


class ProductRouteModel(TimestampMixin, Base):
    """产品工艺路线表（`product_routes`）：定义每种产品必须依次经历哪些工序、消耗多少物料及需要什么工人。

    【外键与唯一约束设计】
    - `UniqueConstraint("product_type", "sequence_no")`：确保同一产品下第 1 道、第 2 道工序编号绝不冲突；
    - `ondelete="RESTRICT"`：如果某工序仍被产品工艺路线引用，禁止直接删除该工序，防止正在生产的工艺路线断链！
    """

    __tablename__ = "product_routes"
    __table_args__ = (UniqueConstraint("product_type", "sequence_no", name="uq_product_seq"),)

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 产品型号（如 PROD_A / PROD_B / PROD_C）
    product_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    # 工序在该产品工艺路线中的先后序号（从 1 开始严格递增，用于 C03 工序前置约束判定）
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    # 对应的标准工序编号，受 RESTRICT 外键保护
    process_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("processes.process_id", ondelete="RESTRICT"),
        nullable=False,
    )
    # 执行该步工序要求操作工人具备的技能标签（如 CNC / ASSEMBLY / QC，C06 约束依据）
    required_skill: Mapped[str] = mapped_column(String(64), nullable=False)
    # 该道工序同时占用的合格操作工人数（如 1 人或 2 人）
    required_workers: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # 该步单件产品消耗的物料 BOM 清单 JSON（如 `[{"material_id": "MAT001", "quantity_per_unit": 2.0}]`，C05 约束依据）
    material_reqs_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)


class ChangeoverRuleModel(TimestampMixin, Base):
    """序列相关换模时间矩阵表（`changeover_rules`）：定义同一台机台从旧产品切换为新产品时的额外准备工时（C04 约束）。

    【业务含义】同产品连续生产（如 A -> A）换模时间为 0；不同产品切换（如 A -> B）需要清洗/换夹具耗费对应 `setup_time` 分钟。
    """

    __tablename__ = "changeover_rules"
    __table_args__ = (UniqueConstraint("from_product", "to_product", name="uq_changeover_pair"),)

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 机台上一道刚刚加工的产品型号
    from_product: Mapped[str] = mapped_column(String(32), nullable=False)
    # 机台接下来准备加工的产品型号
    to_product: Mapped[str] = mapped_column(String(32), nullable=False)
    # 换模切换所需耗时（单位：仿真分钟），排程时必须计入机器占用时段 [start_time, end_time]（start_time 已含换型）
    setup_time: Mapped[float] = mapped_column(Float, nullable=False)
