"""订单与基础产线资源业务编排服务：负责订单校验、状态流转与资源快照查询。

调用方：app/api/orders.py、app/api/machines.py、tests/test_order_service.py。
"""

from sqlalchemy.orm import Session
from app.core.constants import OrderStatus
from app.core.exceptions import BusinessValidationError, NotFoundError
from app.database.repositories import OrderRepository, ResourceRepository
from app.schemas import MachineSchema, OrderCreateSchema, OrderSchema, ResourceSnapshotSchema


class OrderService:
    """订单生命周期校验及设备/资源基础查询服务。"""

    @staticmethod
    def list_orders(db: Session, status: OrderStatus | None = None) -> list[OrderSchema]:
        """查询订单列表，可选按状态过滤。"""
        return OrderRepository.list_all(db, status=status)

    @staticmethod
    def get_order(db: Session, order_id: str) -> OrderSchema:
        """按业务编号获取单条订单，不存在时抛出 NotFoundError。"""
        order = OrderRepository.get_by_id(db, order_id)
        if order is None:
            raise NotFoundError(f"订单 {order_id} 不存在")
        return order

    @staticmethod
    def create_order(db: Session, payload: OrderCreateSchema) -> OrderSchema:
        """校验产品工艺路线存在性后创建新订单。"""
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
        """校验状态合法流转后更新订单状态。"""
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
        """删除未开工或已取消订单；正在加工或已完成订单禁止删除。"""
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
        """获取产线全部设备及其工序能力与故障时间窗。"""
        return ResourceRepository.list_machines(db)

    @staticmethod
    def get_resource_snapshot(
        db: Session,
        current_time: float = 0.0,
    ) -> ResourceSnapshotSchema:
        """获取当前完整产线资源快照。"""
        return ResourceRepository.load_resource_snapshot(db, current_time=current_time)
