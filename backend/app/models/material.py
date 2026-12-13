"""原材料库存主表与在途补货计划 ORM 模型（映射 `materials` 与 `material_arrivals`）。

【调用方】`app/database/repositories/resource_repo.py`、`scripts/init_database.py`。
"""

from sqlalchemy import Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin


class MaterialModel(TimestampMixin, Base):
    """原材料库存主表（`materials`）：记录每种物料在仿真初始时刻（t=0）的在库可用数量。

    【给谁用】`ResourceRepository.list_materials` / `update_material_stock`、物料 Agent 约束评估（C05）。
    """

    __tablename__ = "materials"

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 物料业务编码（如 MAT001~MAT003），全局唯一
    material_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    # 物料中文名称（用于前端物料台账展示与缺料告警）
    material_name: Mapped[str] = mapped_column(String(64), nullable=False)
    # 仿真零点时刻（t=0）初始库存量（浮点兼容按重量/米计量的原料）
    stock_quantity: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class MaterialArrivalModel(TimestampMixin, Base):
    """原材料在途补货计划表（`material_arrivals`）：记录未来各时间点的采购到货批次（支持分批补货）。

    【级联规则】`ondelete="CASCADE"` 保证某物料主记录被删除时，其在途补货明细自动同步清除。
    """

    __tablename__ = "material_arrivals"

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 关联 materials.material_id 的外键
    material_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("materials.material_id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # 该批补货到达入库的仿真时刻（单位：分钟；只有当任务开工时刻 t >= arrival_time 时才能动用这批库存）
    arrival_time: Mapped[float] = mapped_column(Float, nullable=False)
    # 本批次到货增加的可用物料数量
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
