"""扰动事件与注入结果公共 Schema。

调用方：app/api/events.py、app/database/repositories/agent_event_repo.py、simulation/、algorithms/。
"""

from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.core.constants import EventStatus, EventType
from app.schemas.order import OrderSchema


class NewOrderPayloadSchema(BaseModel):
    """插单事件载荷结构；给 POST /api/v1/events/inject 解析 NEW_ORDER 参数使用。"""

    order: OrderSchema


class MachineFailurePayloadSchema(BaseModel):
    """设备故障事件载荷结构；给 POST /api/v1/events/inject 与仿真故障注入使用。"""

    machine_id: str = Field(..., min_length=1, description="发生故障的设备 ID")
    down_start: float = Field(..., ge=0.0, description="故障开始时间（仿真分钟）")
    down_end: float = Field(..., gt=0.0, description="预计恢复时间（仿真分钟）")
    reason: str = Field(default="unexpected_failure", description="故障原因")

    @model_validator(mode="after")
    def validate_failure_window(self) -> "MachineFailurePayloadSchema":
        """校验故障结束时刻必须严格晚于开始时刻，防止零时长或倒挂故障窗。"""
        if self.down_end <= self.down_start:
            raise ValueError("down_end 必须严格大于 down_start")
        return self


class MaterialShortagePayloadSchema(BaseModel):
    """物料短缺事件载荷结构；给 POST /api/v1/events/inject 解析缺料数量与补货到达时刻使用。"""

    material_id: str = Field(..., min_length=1, description="短缺物料 ID")
    shortage_qty: float = Field(..., gt=0.0, description="库存扣减/短缺数量")
    restock_time: float = Field(..., ge=0.0, description="预计补货恢复到达时间（仿真分钟）")
    restock_qty: float = Field(default=0.0, ge=0.0, description="预计补货到达数量（可选）")


class DisturbanceEventSchema(BaseModel):
    """统一扰动事件结构；给 AgentEventRepository、RescheduleComparisonSchema 与事件注入接口使用。"""

    model_config = ConfigDict(from_attributes=True)

    event_id: str = Field(..., min_length=1, description="事件 ID，如 EVT001")
    event_type: EventType = Field(..., description="扰动事件类型")
    event_time: float = Field(..., ge=0.0, description="扰动发生仿真分钟")
    payload: dict = Field(default_factory=dict, description="与事件类型对应的标准载荷字典")
    status: EventStatus = Field(default=EventStatus.PENDING, description="事件处理状态")


class EventInjectionResultSchema(BaseModel):
    """仿真器受理扰动事件后的返回结果；给仿真模块 inject_simulation_event 接口返回使用。"""

    event_id: str
    accepted: bool
    simulation_time: float
    affected_task_ids: list[str] = Field(default_factory=list)
    interrupted_task_ids: list[str] = Field(default_factory=list)
    message: str = ""
