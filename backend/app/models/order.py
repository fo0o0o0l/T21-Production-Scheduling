"""生产订单 ORM 模型（映射数据库 `orders` 表）。

【调用方】`app/database/repositories/order_repo.py`、`scripts/init_database.py`。
"""

from sqlalchemy import Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column
from app.core.constants import OrderStatus
from app.models.base import Base, TimestampMixin


class OrderModel(TimestampMixin, Base):
    """生产订单数据表（`orders`）。

    【职责】持久化产线接收到的全部客户订单与紧急插单记录。
    【为什么同时有 `id` 和 `order_id`？】
    - `id` 是数据库内部物理自增主键（整数索引更快、外键引用稳定）；
    - `order_id` 是业务编码（如 `O001`~`O015`，加了 `unique=True` 唯一索引防止重复录单，也作为 `production_tasks` 的外键引用目标）。
    """

    __tablename__ = "orders"

    # 数据库内部物理自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 业务订单编号（如 O001，全局唯一且加索引以加速按编号查询与外键关联）
    order_id: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    # 产品型号编码（如 PROD_A / PROD_B / PROD_C），需在 product_routes 中有对应工艺路线
    product_type: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    # 订单需求生产批量（正整数件数），直接决定各工序总加工时长 = 批量 * 设备单件工时
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    # 订单优先级权重（如 1~10，数值越大越紧急，加急插单通常取较高权重）
    priority: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    # 订单释放/到达产线的仿真时刻（单位：分钟；最早开工时间不得早于此值，即 C01 约束的一部分）
    release_time: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # 客户要求交货截止时刻（单位：分钟；实际完工晚于此值计为延期 Tardiness）
    due_time: Mapped[float] = mapped_column(Float, nullable=False)
    # 订单状态字符串（对应 OrderStatus 枚举值：PENDING / SCHEDULED / PROCESSING / COMPLETED / CANCELLED）
    status: Mapped[str] = mapped_column(String(32), default=OrderStatus.PENDING.value, nullable=False)
