"""订单 ORM 模型（映射 orders 表）。

调用方：app/database/repositories/order_repo.py、scripts/init_database.py。
"""

from sqlalchemy import Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from app.core.constants import OrderStatus
from app.models.base import Base, TimestampMixin


class OrderModel(TimestampMixin, Base):
    """订单表（orders）。"""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    product_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    release_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    due_time: Mapped[float] = mapped_column(Float, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default=OrderStatus.PENDING.value, nullable=False)
