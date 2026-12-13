"""订单与基础产线资源业务编排服务：负责订单校验、状态流转与资源快照查询。

调用方：app/api/orders.py、app/api/machines.py、tests/test_order_service.py。
"""

from sqlalchemy.orm import Session
from app.core.constants import OrderStatus
from app.core.exceptions import BusinessValidationError, NotFoundError
from app.database.repositories import OrderRepository, ResourceRepository
from app.schemas import MachineSchema, OrderCreateSchema, OrderSchema, ResourceSnapshotSchema


class OrderService:
    """订单生命周期校验及设备/资源查询服务类；给成员 C 的 orders.py、machines.py 路由及测试调用。"""

    @staticmethod
    def list_orders(db: Session, status: OrderStatus | None = None) -> list[OrderSchema]:
        """查询订单列表（可选按状态过滤）；给 GET /api/v1/orders 调用。"""
        return OrderRepository.list_all(db, status=status)

    @staticmethod
    def get_order(db: Session, order_id: str) -> OrderSchema:
        """查询单条订单（不存在抛 NotFoundError 转 404）；给 GET /api/v1/orders/{order_id} 调用。"""
        order = OrderRepository.get_by_id(db, order_id)
        if order is None:
            raise NotFoundError(f"订单 {order_id} 不存在")
        return order

    @staticmethod
    def create_order(db: Session, payload: OrderCreateSchema) -> OrderSchema:
        """先核验产品存在工艺路线再建单（防排程阶段找不到工序）；给 POST /api/v1/orders 调用。"""
        routes = ResourceRepository.list_process_routes(db, product_type=payload.product_type)
        if not routes:
            raise BusinessValidationError(
                f"不支持的产品类型 '{payload.product_type}'：未配置对应工艺路线"
            )
        return OrderRepository.create(db, payload)

    @staticmethod
    def update_order_status(
        db: Session,
        order_id: str,
        status: OrderStatus,
    ) -> OrderSchema:
        """校验状态流转守卫（已完成订单禁止回退 PENDING）；给 PATCH /api/v1/orders/{order_id}/status 调用。"""
        current = OrderRepository.get_by_id(db, order_id)
        if current is None:
            raise NotFoundError(f"订单 {order_id} 不存在")

        if current.status == OrderStatus.COMPLETED and status == OrderStatus.PENDING:
            raise BusinessValidationError(
                f"已完成订单 {order_id} 禁止回退为 PENDING 状态"
            )

        updated = OrderRepository.update_status(db, order_id, status)
        if updated is None:
            raise NotFoundError(f"订单 {order_id} 不存在")
        return updated

    @staticmethod
    def delete_order(db: Session, order_id: str) -> None:
        """安全删除订单（加工中或已完成订单禁止删除以防任务断链）；给 DELETE /api/v1/orders/{order_id} 调用。"""
        current = OrderRepository.get_by_id(db, order_id)
        if current is None:
            raise NotFoundError(f"订单 {order_id} 不存在")

        if current.status in (OrderStatus.PROCESSING, OrderStatus.COMPLETED):
            raise BusinessValidationError(
                f"订单 {order_id} 当前状态为 {current.status.value}，禁止删除"
            )

        OrderRepository.delete(db, order_id)

    @staticmethod
    def list_machines(db: Session) -> list[MachineSchema]:
        """获取全部设备能力、状态与故障窗；给 GET /api/v1/machines 调用。"""
        return ResourceRepository.list_machines(db)

    @staticmethod
    def get_resource_snapshot(
        db: Session,
        current_time: float = 0.0,
    ) -> ResourceSnapshotSchema:
        """获取完整产线资源快照；给 GET /api/v1/resources/snapshot 调用。"""
        return ResourceRepository.load_resource_snapshot(db, current_time=current_time)
