"""订单数据访问仓储（Repository）：负责 `orders` 表的增删改查、防重校验与自动编号生成。

【模块定位与设计约定】
- 本层只负责“怎么把订单安全地存进/取出数据库”，不负责工艺路线校验等业务规则（那些在 `OrderService` 中完成）。
- 所有对外的查询和写操作返回值均通过 `OrderSchema.model_validate(row)` 转换为纯数据 Pydantic 对象，
  避免直接暴露 SQLAlchemy ORM 实例给上层或路由序列化。
- 调用方：`app/services/order_service.py`、`app/api/_runtime_bridge.py`、`tests/test_repositories_and_app.py`。
"""

import re
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.constants import OrderStatus
from app.core.exceptions import ConflictError
from app.models import OrderModel
from app.schemas import OrderCreateSchema, OrderSchema


class OrderRepository:
    """订单仓储类（全部使用 `@staticmethod` 无状态方法，直接传入 `db: Session` 操作事务）。

    【给谁用】`OrderService`、过渡运行适配器 `_runtime_bridge`、单元测试。
    """

    @staticmethod
    def list_all(db: Session, status: OrderStatus | None = None) -> list[OrderSchema]:
        """按订单编号升序查询订单列表，支持按状态过滤。

        【调用方】`OrderService.list_orders`、`_runtime_bridge.ensure_state`（加载仿真初始订单池）。
        【参数】
        - db：SQLAlchemy 数据库会话；
        - status：可选 `OrderStatus` 枚举，传入时只返回该状态的订单，不传则返回全量。
        """
        # 步骤 1：构造基础查询，默认按 order_id 字母数字升序排列（如 O001, O002...）
        stmt = select(OrderModel).order_by(OrderModel.order_id.asc())
        # 步骤 2：若指定了状态筛选，追加 WHERE status = ... 条件（注意数据库列存的是枚举的 .value 字符串）
        if status is not None:
            stmt = stmt.where(OrderModel.status == status.value)
        # 步骤 3：执行查询并逐条转换为 Pydantic OrderSchema 返回
        rows = db.scalars(stmt).all()
        return [OrderSchema.model_validate(row) for row in rows]

    @staticmethod
    def get_by_id(db: Session, order_id: str) -> OrderSchema | None:
        """按业务订单号（如 `O001`）精确查询单条订单，查不到返回 `None`。

        【调用方】`OrderService.get_order`、`OrderService.update_order_status`、`_runtime_bridge.inject_event_and_reschedule`。
        """
        row = db.scalar(select(OrderModel).where(OrderModel.order_id == order_id))
        return OrderSchema.model_validate(row) if row is not None else None

    @staticmethod
    def next_order_id(db: Session) -> str:
        """扫描现有 `Oxxx` 格式订单号中的最大数字序号，自动递增生成下一个编号（例如 `O016`）。

        【调用方】本类 `create()` 方法（当前端新建订单或紧急插单未手填 `order_id` 时自动补号）。
        【为什么不直接用数据库自增主键 `id` 拼订单号？】
        因为业务上允许手动传入固定编号（如测试插入 `O999` 或基准算例 `O001~O015`），且中间删单后自增 `id` 会有空洞；
        通过正则 `r"O(\\d+)"` 扫描现存最大序号并 `+1` 格式化为三位补零（`:03d`），即使超过 `O999` 也能自然进位成 `O1000`。
        """
        ids = db.scalars(select(OrderModel.order_id)).all()
        max_num = 0
        for oid in ids:
            match = re.fullmatch(r"O(\d+)", oid)
            if match:
                max_num = max(max_num, int(match.group(1)))
        return f"O{max_num + 1:03d}"

    @staticmethod
    def create(db: Session, order: OrderSchema | OrderCreateSchema) -> OrderSchema:
        """向 `orders` 表写入一条新订单（若编号已存在则抛 `ConflictError` 防止静默覆盖）。

        【调用方】`OrderService.create_order`、`_runtime_bridge.inject_event_and_reschedule`（紧急插单落库）。
        【参数说明】兼容 `OrderCreateSchema`（前端创建入参，`order_id` 可为空、状态默认 `PENDING`）
        以及完整的 `OrderSchema`（基准数据或测试直接指定 `order_id` 和 `status`）。
        """
        # 步骤 1：兼容两种输入类型，补齐 order_id 与初始状态
        if isinstance(order, OrderCreateSchema):
            order_id = order.order_id or OrderRepository.next_order_id(db)
            status = OrderStatus.PENDING
        else:
            order_id = order.order_id
            status = order.status

        # 步骤 2：前置唯一性查重，提前抛出可读的业务异常 ConflictError(409) 而非底层 IntegrityError(500)
        exists = db.scalar(select(OrderModel).where(OrderModel.order_id == order_id))
        if exists is not None:
            raise ConflictError(f"订单 {order_id} 已存在")

        # 步骤 3：构造 ORM 实体 -> 加入会话 -> 提交事务 -> refresh 回读数据库生成的时间戳等字段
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
        """更新指定订单的生命周期状态（若订单不存在返回 `None` 交由 Service 抛 404）。

        【调用方】`OrderService.update_order_status`、仿真订单状态同步。
        """
        row = db.scalar(select(OrderModel).where(OrderModel.order_id == order_id))
        if row is None:
            return None
        row.status = status.value
        db.commit()
        db.refresh(row)
        return OrderSchema.model_validate(row)

    @staticmethod
    def delete(db: Session, order_id: str) -> bool:
        """从数据库物理删除指定订单（成功返回 `True`，订单不存在返回 `False`）。

        【调用方】`OrderService.delete_order`。
        【注意】由于 `production_tasks.order_id` 设有 `ON DELETE CASCADE` 外键，删除订单会自动级联清理其关联任务。
        """
        row = db.scalar(select(OrderModel).where(OrderModel.order_id == order_id))
        if row is None:
            return False
        db.delete(row)
        db.commit()
        return True
