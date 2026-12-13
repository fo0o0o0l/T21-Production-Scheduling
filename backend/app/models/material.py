"""物料库存与在途补货计划 ORM 模型（materials / material_arrivals）。

调用方：app/database/repositories/resource_repo.py、scripts/init_database.py。
"""

from sqlalchemy import Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin


class MaterialModel(TimestampMixin, Base):
    """物料库存主表（materials）：存储物料编码、名称与当前库存；给 ResourceRepository 与 init_database.py 使用。"""

    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    material_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    material_name: Mapped[str] = mapped_column(String(64), nullable=False)
    stock_quantity: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class MaterialArrivalModel(TimestampMixin, Base):
    """物料在途补货表（material_arrivals）：按外键关联主表，记录未来到货时间与数量；给 ResourceRepository 使用。"""

    __tablename__ = "material_arrivals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    material_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("materials.material_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    arrival_time: Mapped[float] = mapped_column(Float, nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
