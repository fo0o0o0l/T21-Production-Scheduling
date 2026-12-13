"""订单公共 Pydantic Schema。

调用方：app/api/orders.py、app/services/order_service.py、simulation/、algorithms/、scripts/generate_data.py。
"""

from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.core.constants import OrderStatus


class OrderCreateSchema(BaseModel):
    """创建新订单请求结构；给 POST /api/v1/orders 接口与 OrderService.create_order 校验入参使用。"""

    order_id: str | None = Field(default=None, description="订单编号（未传时可由服务端生成，如 O016）")
    product_type: str = Field(..., min_length=1, description="产品类型，如 A/B/C/D")
    quantity: int = Field(..., gt=0, description="订单批量（必须大于 0）")
    priority: int = Field(default=1, ge=1, le=3, description="优先级：1=普通，2=重要，3=加急插单")
    release_time: float = Field(default=0.0, ge=0.0, description="订单释放时间（仿真分钟）")
    due_time: float = Field(..., gt=0.0, description="要求交期（仿真分钟）")

    @model_validator(mode="after")
    def validate_due_after_release(self) -> "OrderCreateSchema":
        """校验交期不早于释放时间，防止生成数学上不可行订单。"""
        if self.due_time < self.release_time:
            raise ValueError("due_time 不能早于 release_time")
        return self


class OrderSchema(BaseModel):
    """系统内标准订单数据契约；给仿真、算法、仓储、API 与前端订单页共同使用。"""

    model_config = ConfigDict(from_attributes=True)

    order_id: str = Field(..., min_length=1, description="订单业务 ID，如 O001")
    product_type: str = Field(..., min_length=1, description="产品类型")
    quantity: int = Field(..., gt=0, description="订单批量")
    priority: int = Field(default=1, ge=1, le=3, description="优先级（1~3）")
    release_time: float = Field(..., ge=0.0, description="释放时间（仿真分钟）")
    due_time: float = Field(..., gt=0.0, description="交付期限（仿真分钟）")
    status: OrderStatus = Field(default=OrderStatus.PENDING, description="订单状态")

    @model_validator(mode="after")
    def validate_due_after_release(self) -> "OrderSchema":
        """校验交期不早于释放时间；构造或反序列化 OrderSchema 时自动触发。"""
        if self.due_time < self.release_time:
            raise ValueError("OrderSchema.due_time 不能早于 release_time")
        return self
