"""订单数据访问仓储：封装 orders 表读写与自动编号生成。

调用方：app/services/order_service.py、app/api/_runtime_bridge.py、tests/test_repositories_and_app.py。
"""

import re
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.constants import OrderStatus
from app.core.exceptions import ConflictError
from app.models import OrderModel
from app.schemas import OrderCreateSchema, OrderSchema


class OrderRepository:
    """封装订单表（orders）的读写与强类型转换。"""

    @staticmethod
    def list_all(db: Session, status: OrderStatus | None = None) -> list[OrderSchema]:
        """查询订单列表，可选按状态过滤。"""
        stmt = select(OrderModel).order_by(OrderModel.order_id.asc())
        if status is not None:
            stmt = stmt.where(OrderModel.status == status.value)
        rows = db.scalars(stmt).all()
        return [OrderSchema.model_validate(row) for row in rows]

    @staticmethod
    def get_by_id(db: Session, order_id: str) -> OrderSchema | None:
        """按业务编号查询单条订单。"""
        row = db.scalar(select(OrderModel).where(OrderModel.order_id == order_id))
        return OrderSchema.model_validate(row) if row is not None else None

    @staticmethod
    def next_order_id(db: Session) -> str:
        """扫描现有 Oxxx 编号并返回下一个自增订单 ID。"""
        ids = db.scalars(select(OrderModel.order_id)).all()
        max_num = 0
        for oid in ids:
            match = re.fullmatch(r"O(\d+)", oid)
            if match:
                max_num = max(max_num, int(match.group(1)))
        return f"O{max_num + 1:03d}"

    @staticmethod
    def create(db: Session, order: OrderSchema | OrderCreateSchema) -> OrderSchema:
        """创建新订单；若 order_id 已存在则抛出 ConflictError。"""
        if isinstance(order, OrderCreateSchema):
            order_id = order.order_id or OrderRepository.next_order_id(db)
            status = OrderStatus.PENDING
        else:
            order_id = order.order_id
            status = order.status

        exists = db.scalar(select(OrderModel).where(OrderModel.order_id == order_id))
        if exists is not None:
            raise ConflictError(f"订单 {order_id} 已存在")

        row = OrderModel(
            order_id=order_id,
            product_type=order.product_type,
            quantity=order.quantity,
            priority=order.priority,
            release_time=order.release_time,
            due_time=order.due_time,
            status=status.value,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return OrderSchema.model_validate(row)

    @staticmethod
    def update_status(db: Session, order_id: str, status: OrderStatus) -> OrderSchema | None:
        """更新订单状态。"""
        row = db.scalar(select(OrderModel).where(OrderModel.order_id == order_id))
        if row is None:
            return None
        row.status = status.value
        db.commit()
        db.refresh(row)
        return OrderSchema.model_validate(row)

    @staticmethod
    def delete(db: Session, order_id: str) -> bool:
        """删除指定订单，成功返回 True，不存在返回 False。"""
        row = db.scalar(select(OrderModel).where(OrderModel.order_id == order_id))
        if row is None:
            return False
        db.delete(row)
        db.commit()
        return True
