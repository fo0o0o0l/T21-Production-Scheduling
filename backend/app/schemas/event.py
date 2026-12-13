"""动态扰动事件与三类强类型载荷公共 Schema 模块。

【设计亮点】
前端注入突发事件或脚本构造测试算例时，`DisturbanceEventSchema.payload` 为了通用性存成 `dict`；
但进入业务逻辑（如 `_runtime_bridge.py` 与 `events.py`）前，会先按 `event_type` 用下面对应的
`NewOrderPayloadSchema` / `MachineFailurePayloadSchema` / `MaterialShortagePayloadSchema` 做强校验，
确保少字段或时间倒挂时能第一时间报错！
【调用方】`app/api/events.py`、`app/api/_runtime_bridge.py`、`app/database/repositories/agent_event_repo.py`。
"""

from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.core.constants import EventStatus, EventType
from app.schemas.order import OrderSchema


class NewOrderPayloadSchema(BaseModel):
    """紧急插单（`NEW_ORDER`）事件载荷结构。

    【给谁用】`POST /api/v1/events/inject` 解析前端传来的加急订单参数，并交由 `OrderRepository.create` 写入数据库。
    """

    # 嵌套的完整订单信息（含产品型号、加急批量、优先级与紧凑交期）
    order: OrderSchema


class MachineFailurePayloadSchema(BaseModel):
    """设备突发故障（`MACHINE_FAILURE`）事件载荷结构。

    【给谁用】`POST /api/v1/events/inject`、数字孪生仿真故障窗口注入与受影响工序中断判定。
    """

    # 发生故障停机的设备 ID（如 M001）
    machine_id: str = Field(..., min_length=1, description="发生故障的设备 ID")
    # 故障停机开始时刻（仿真分钟，要求 >= 0.0）
    down_start: float = Field(..., ge=0.0, description="故障开始时间（仿真分钟）")
    # 预计维修恢复完成时刻（仿真分钟，要求严格 > 0.0）
    down_end: float = Field(..., gt=0.0, description="预计恢复时间（仿真分钟）")
    # 故障具体原因备注（如 "SPINDLE_OVERHEAT" 主轴过热）
    reason: str = Field(default="unexpected_failure", description="故障原因")

    @model_validator(mode="after")
    def validate_failure_window(self) -> "MachineFailurePayloadSchema":
        """模型后置校验：故障修复恢复时刻 `down_end` 必须严格晚于发生时刻 `down_start`。

        【为什么严格要求 `>` 而非 `>=`？】零时长（`down_start == down_end`）相当于没故障，没有重调度意义。
        """
        if self.down_end <= self.down_start:
            raise ValueError("down_end 必须严格大于 down_start")
        return self


class MaterialShortagePayloadSchema(BaseModel):
    """物料临时短缺/减损（`MATERIAL_SHORTAGE`）事件载荷结构。

    【给谁用】`POST /api/v1/events/inject`、库存时间线动态扣减与延迟补货规划。
    """

    # 受影响的物料编号（如 MAT001）
    material_id: str = Field(..., min_length=1, description="短缺物料 ID")
    # 在事件时刻发生的库存损耗或报废扣减数量（> 0）
    shortage_qty: float = Field(..., gt=0.0, description="库存扣减/短缺数量")
    # 采购加急补货预计到达的仿真时刻（分钟）
    restock_time: float = Field(..., ge=0.0, description="预计补货恢复到达时间（仿真分钟）")
    # 加急补货到库数量（0.0 表示仅扣减当前可用库存而不追加后续到货）
    restock_qty: float = Field(default=0.0, ge=0.0, description="预计补货到达数量（可选）")


class DisturbanceEventSchema(BaseModel):
    """统一扰动事件外层信封结构（与 `simulation_events` 数据库表逐字段对应）。

    【给谁用】`AgentEventRepository`、`RescheduleComparisonSchema.event`、事件列表查询接口。
    """

    model_config = ConfigDict(from_attributes=True)

    # 事件唯一标识（如 EVT001）
    event_id: str = Field(..., min_length=1, description="事件 ID，如 EVT001")
    # 三类事件枚举值之一（NEW_ORDER / MACHINE_FAILURE / MATERIAL_SHORTAGE）
    event_type: EventType = Field(..., description="扰动事件类型")
    # 事件在仿真世界爆发的时刻（仿真分钟，即切入局部重调度的基准时间线 t_now）
    event_time: float = Field(..., ge=0.0, description="扰动发生仿真分钟")
    # 异构事件参数字典（按 event_type 对应上方三类 Payload Schema）
    payload: dict = Field(default_factory=dict, description="与事件类型对应的标准载荷字典")
    # 事件处理流转状态（PENDING / PROCESSED / FAILED）
    status: EventStatus = Field(default=EventStatus.PENDING, description="事件处理状态")


class EventInjectionResultSchema(BaseModel):
    """仿真内核受理单条扰动事件后的底层即时响应摘要（供后续独立仿真器接口返回）。"""

    # 事件 ID
    event_id: str
    # 是否被仿真内核成功接纳（如事件目标机器不存在时可能 False）
    accepted: bool
    # 受理时的仿真时钟时刻
    simulation_time: float
    # 直接波及需要重排的任务 ID 列表
    affected_task_ids: list[str] = Field(default_factory=list)
    # 若事件发生在某任务加工中途导致其中断，记录这些被强制打断的任务 ID
    interrupted_task_ids: list[str] = Field(default_factory=list)
    # 处理摘要说明文字
    message: str = ""
