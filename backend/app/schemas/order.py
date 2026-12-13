"""生产订单公共 Pydantic Schema 模块：区分“创建请求入参”与“系统标准订单模型”。

【为什么分成 `OrderCreateSchema` 和 `OrderSchema` 两个类？】
- 下单时客户端通常不需要手填 `order_id`（可由后端按 O016 自动递增生成）和 `status`（新建固定为 PENDING）；
- 而在数据库读出、仿真和算法内部流转时，`order_id` 与 `status` 必须是非空确定字段。
拆分两个 Schema 可让接口入参校验更友好，同时保证核心调度域模型严格完整。

【调用方】`app/services/order_service.py`、`app/database/repositories/order_repo.py`、`scripts/generate_data.py`、`api/`。
"""

from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.core.constants import OrderStatus


class OrderCreateSchema(BaseModel):
    """创建新订单的请求体契约。

    【给谁用】`OrderService.create_order`、后续 `POST /api/v1/orders` 接口入参验证。
    """

    # 订单业务编号（选填：不传时 OrderRepository.next_order_id 自动生成如 O016）
    order_id: str | None = Field(default=None, description="订单编号（未传时可由服务端生成，如 O016）")
    # 产品型号（如 PROD_A / PROD_B / PROD_C，实际落库前会在 OrderService 校验其工艺路线是否存在）
    product_type: str = Field(..., min_length=1, description="产品类型，如 A/B/C/D")
    # 生产批量（必须为严格正整数 gt=0）
    quantity: int = Field(..., gt=0, description="订单批量（必须大于 0）")
    # 订单优先级（1=普通，2=重要，3=加急插单；范围锁定 1~3 防畸形权重）
    priority: int = Field(default=1, ge=1, le=3, description="优先级：1=普通，2=重要，3=加急插单")
    # 最早可投产仿真时刻（分钟），即订单到达产线的时刻（C01 开工下界）
    release_time: float = Field(default=0.0, ge=0.0, description="订单释放时间（仿真分钟）")
    # 客户期望最晚交货期限（分钟，必须严格 > 0）
    due_time: float = Field(..., gt=0.0, description="要求交期（仿真分钟）")

    @model_validator(mode="after")
    def validate_due_after_release(self) -> "OrderCreateSchema":
        """跨字段规则校验：要求交付期限 `due_time` 不得早于订单到达时刻 `release_time`。

        【目的】尽早在 API 入口拦截逻辑矛盾的非法订单（返回 HTTP 422），避免错误数据进入调度器。
        """
        if self.due_time < self.release_time:
            raise ValueError("due_time 不能早于 release_time")
        return self


class OrderSchema(BaseModel):
    """系统全局通用订单标准模型（用于持久层映射、仿真状态快照、排程算法输入及 API 响应）。

    【config_dict 说明】`from_attributes=True` 使 `OrderRepository` 可直接通过
    `OrderSchema.model_validate(orm_row)` 把 SQLAlchemy `OrderModel` 实例转成纯 Pydantic 对象。
    """

    model_config = ConfigDict(from_attributes=True)

    # 唯一订单业务 ID（如 O001）
    order_id: str = Field(..., min_length=1, description="订单业务 ID，如 O001")
    # 产品型号
    product_type: str = Field(..., min_length=1, description="产品类型")
    # 生产数量
    quantity: int = Field(..., gt=0, description="订单批量")
    # 优先级 1~3
    priority: int = Field(default=1, ge=1, le=3, description="优先级（1~3）")
    # 订单释放仿真时刻（分钟）
    release_time: float = Field(..., ge=0.0, description="释放时间（仿真分钟）")
    # 交付期限（分钟）
    due_time: float = Field(..., gt=0.0, description="交付期限（仿真分钟）")
    # 当前生命周期状态（PENDING / SCHEDULED / PROCESSING / COMPLETED / CANCELLED）
    status: OrderStatus = Field(default=OrderStatus.PENDING, description="订单状态")

    @model_validator(mode="after")
    def validate_due_after_release(self) -> "OrderSchema":
        """保证任何途径构造的 `OrderSchema` 都满足 `due_time >= release_time`。"""
        if self.due_time < self.release_time:
            raise ValueError("OrderSchema.due_time 不能早于 release_time")
        return self
