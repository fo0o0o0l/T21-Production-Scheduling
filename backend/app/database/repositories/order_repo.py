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
    """订单仓储类（封装 orders 表 CRUD 与自增编码）；给 OrderService、_runtime_bridge 与测试调用。"""

    @staticmethod
    def list_all(db: Session, status: OrderStatus | None = None) -> list[OrderSchema]:
        """按 order_id 升序查询订单列表；给 OrderService.list_orders 与 _runtime_bridge.ensure_state 调用。"""
        stmt = select(OrderModel).order_by(OrderModel.order_id.asc())
        if status is not None:
            stmt = stmt.where(OrderModel.status == status.value)
        rows = db.scalars(stmt).all()
        return [OrderSchema.model_validate(row) for row in rows]

    @staticmethod
    def get_by_id(db: Session, order_id: str) -> OrderSchema | None:
        """按业务编号查询单条订单（不存在返回 None）；给 OrderService 与 _runtime_bridge.inject_event_and_reschedule 调用。"""
        row = db.scalar(select(OrderModel).where(OrderModel.order_id == order_id))
        return OrderSchema.model_validate(row) if row is not None else None

    @staticmethod
    def next_order_id(db: Session) -> str:
        """扫描现有 Oxxx 最大序号并返回下一个订单编号（如 O016）；给本类 create 方法自动补号使用。"""
        ids = db.scalars(select(OrderModel.order_id)).all()
        max_num = 0
        for oid in ids:
            match = re.fullmatch(r"O(\d+)", oid)
            if match:
                max_num = max(max_num, int(match.group(1)))
        return f"O{max_num + 1:03d}"

    @staticmethod
    def create(db: Session, order: OrderSchema | OrderCreateSchema) -> OrderSchema:
        """新增订单（order_id 重复时抛 ConflictError 防覆盖）；给 OrderService.create_order 与插单重调度调用。"""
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
        """更新指定订单状态；给 OrderService.update_order_status 调用。"""
        row = db.scalar(select(OrderModel).where(OrderModel.order_id == order_id))
        if row is None:
            return None
        row.status = status.value
        db.commit()
        db.refresh(row)
        return OrderSchema.model_validate(row)

    @staticmethod
    def delete(db: Session, order_id: str) -> bool:
        """物理删除指定订单（成功 True，不存在 False）；给 OrderService.delete_order 调用。"""
        row = db.scalar(select(OrderModel).where(OrderModel.order_id == order_id))
        if row is None:
            return False
        db.delete(row)
        db.commit()
        return True
