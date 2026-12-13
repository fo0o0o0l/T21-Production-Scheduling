"""订单生命周期管理与产线基础资源业务编排服务（Service Layer）。

【模块定位】
- 本模块位于 `api/`（接口层）与 `repositories/`（仓储层）之间，专门承担需要“跨表判断”或“状态机守卫”的业务规则校验；
- 异常约定：凡校验不通过或资源找不到，统一抛出 `app.core.exceptions` 定义的业务异常（`NotFoundError` / `BusinessValidationError`），
  由 `app/main.py` 全局异常拦截器自动转为统一 JSON 返回前端，不在服务层手动拼 HTTPResponse。
- 调用方：`app/api/orders.py`（成员 C 待实现）、`app/api/machines.py`（成员 C 待实现）、`tests/test_order_service.py`。
"""

from sqlalchemy.orm import Session
from app.core.constants import OrderStatus
from app.core.exceptions import BusinessValidationError, NotFoundError
from app.database.repositories import OrderRepository, ResourceRepository
from app.schemas import MachineSchema, OrderCreateSchema, OrderSchema, ResourceSnapshotSchema


class OrderService:
    """订单与基础产线资源业务编排服务类（无状态静态方法集合）。"""

    @staticmethod
    def list_orders(db: Session, status: OrderStatus | None = None) -> list[OrderSchema]:
        """查询订单列表，支持按生命周期状态筛选。

        【调用方】`GET /api/v1/orders`。
        """
        return OrderRepository.list_all(db, status=status)

    @staticmethod
    def get_order(db: Session, order_id: str) -> OrderSchema:
        """按编号查询单条订单详情；若不存在直接抛出 `NotFoundError`（自动转 HTTP 404）。

        【调用方】`GET /api/v1/orders/{order_id}`。
        """
        order = OrderRepository.get_by_id(db, order_id)
        if order is None:
            raise NotFoundError(f"订单 {order_id} 不存在")
        return order

    @staticmethod
    def create_order(db: Session, payload: OrderCreateSchema) -> OrderSchema:
        """创建生产订单（含跨表工艺路线校验）。

        【调用方】`POST /api/v1/orders`。
        【为什么不能直接调 `OrderRepository.create`？】
        因为 `OrderRepository` 只看 `orders` 表，万一用户下单填了不存在的产品型号（如 `"X"`），订单虽能插进数据库，
        但一进入排程阶段就会因为找不到对应工艺步骤而崩溃！因此必须在 Service 层先查 `product_routes` 拦截。
        """
        # 步骤 1：核验目标产品型号是否在工艺路线表中至少配置了 1 道工序
        routes = ResourceRepository.list_process_routes(db, product_type=payload.product_type)
        if not routes:
            raise BusinessValidationError(
                f"不支持的产品类型 '{payload.product_type}'：未配置对应工艺路线"
            )
        # 步骤 2：校验通过后再委托仓储层自动补号并写库
        return OrderRepository.create(db, payload)

    @staticmethod
    def update_order_status(
        db: Session,
        order_id: str,
        status: OrderStatus,
    ) -> OrderSchema:
        """更新订单状态（包含状态机单向不可逆守卫校验）。

        【调用方】`PATCH /api/v1/orders/{order_id}/status`。
        【状态机守卫规则】
        - 若订单根本不存在 -> 抛 `NotFoundError`（404）；
        - 若订单已完工（`COMPLETED`），禁止人为倒退回未排产（`PENDING`），防止破坏历史台账与重调度冻结逻辑（422）。
        """
        # 步骤 1：先查当前订单确认存在并取得旧状态
        current = OrderRepository.get_by_id(db, order_id)
        if current is None:
            raise NotFoundError(f"订单 {order_id} 不存在")

        # 步骤 2：拦截非法的状态倒退流转
        if current.status == OrderStatus.COMPLETED and status == OrderStatus.PENDING:
            raise BusinessValidationError(
                f"已完成订单 {order_id} 禁止回退为 PENDING 状态"
            )

        # 步骤 3：委托仓储层落库更新并返回最新实体
        updated = OrderRepository.update_status(db, order_id, status)
        if updated is None:
            raise NotFoundError(f"订单 {order_id} 不存在")
        return updated

    @staticmethod
    def delete_order(db: Session, order_id: str) -> None:
        """安全删除订单（保护正在加工或已归档完工的历史数据）。

        【调用方】`DELETE /api/v1/orders/{order_id}`。
        【为什么禁止删除 `PROCESSING` / `COMPLETED` 订单？】
        `production_tasks` 与 `orders` 之间设置了外键级联删除（CASCADE）。若允许删除正在加工或已完工订单，
        会把甘特图正在执行的工序及历史绩效记录一并抹除，破坏数据一致性。仅待排/未投产订单允许删单。
        """
        # 步骤 1：先确认订单存在
        current = OrderRepository.get_by_id(db, order_id)
        if current is None:
            raise NotFoundError(f"订单 {order_id} 不存在")

        # 步骤 2：状态守卫，拦截加工中与已完工订单
        if current.status in (OrderStatus.PROCESSING, OrderStatus.COMPLETED):
            raise BusinessValidationError(
                f"订单 {order_id} 当前状态为 {current.status.value}，禁止删除"
            )

        # 步骤 3：物理删除订单记录
        OrderRepository.delete(db, order_id)

    @staticmethod
    def list_machines(db: Session) -> list[MachineSchema]:
        """获取全厂 8 台设备的实时状态、兼容工序及停机不可用时间窗列表。

        【调用方】`GET /api/v1/machines`。
        """
        return ResourceRepository.list_machines(db)

    @staticmethod
    def get_resource_snapshot(
        db: Session,
        current_time: float = 0.0,
    ) -> ResourceSnapshotSchema:
        """一键获取当前产线全部静态与半静态资源完整快照。

        【调用方】`GET /api/v1/resources/snapshot` 及测试验证。
        """
        return ResourceRepository.load_resource_snapshot(db, current_time=current_time)
