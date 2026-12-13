"""工序字典、产品工艺路线与换型规则 ORM 模型（processes / product_routes / changeover_rules）。

调用方：app/database/repositories/resource_repo.py、scripts/init_database.py。
"""

from sqlalchemy import Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin


class ProcessModel(TimestampMixin, Base):
    """基础工序字典表（processes）：存储 P001~P003 工序编号与名称；给 ResourceRepository 与外键父表引用。"""

    __tablename__ = "processes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    process_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    process_name: Mapped[str] = mapped_column(String(64), nullable=False)


class ProductRouteModel(TimestampMixin, Base):
    """产品工艺路线表（product_routes）：定义各产品工序顺序、技能需求及物料 BOM JSON；给 ResourceRepository 使用。"""

    __tablename__ = "product_routes"
    __table_args__ = (UniqueConstraint("product_type", "sequence_no", name="uq_product_seq"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    process_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("processes.process_id", ondelete="RESTRICT"),
        nullable=False,
    )
    required_skill: Mapped[str] = mapped_column(String(64), nullable=False)
    required_workers: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    material_reqs_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)


class ChangeoverRuleModel(TimestampMixin, Base):
    """序列相关换型矩阵表（changeover_rules）：定义产品切换耗时（联合唯一）；给 ResourceRepository 与算法计算换型使用。"""

    __tablename__ = "changeover_rules"
    __table_args__ = (UniqueConstraint("from_product", "to_product", name="uq_changeover_pair"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    from_product: Mapped[str] = mapped_column(String(32), nullable=False)
    to_product: Mapped[str] = mapped_column(String(32), nullable=False)
    setup_time: Mapped[float] = mapped_column(Float, nullable=False)
