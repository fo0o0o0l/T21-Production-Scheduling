"""设备资源公共 Schema。

调用方：app/api/machines.py、app/database/repositories/resource_repo.py、simulation/、agents/、algorithms/。
"""

from pydantic import BaseModel, ConfigDict, Field
from app.core.constants import MachineStatus
from app.schemas.common import TimeWindowSchema


class MachineSchema(BaseModel):
    """数字孪生设备契约模型（含兼容工序、单件工时与故障窗）；给仿真、DeviceAgent、调度器与前端监控页使用。"""

    model_config = ConfigDict(from_attributes=True)

    machine_id: str = Field(..., min_length=1, description="设备 ID，如 M001")
    machine_type: str = Field(..., min_length=1, description="设备类型，如 CNC/WELD/ASSEMBLY")
    process_ids: list[str] = Field(default_factory=list, description="具备加工能力的工序 ID 列表")
    processing_times: dict[str, float] = Field(
        default_factory=dict,
        description="各兼容工序单件标准加工时间映射 {process_id: 分钟/件}",
    )
    status: MachineStatus = Field(default=MachineStatus.IDLE, description="当前设备状态")
    available_time: float = Field(default=0.0, ge=0.0, description="设备下次最早可用仿真分钟")
    current_product_type: str | None = Field(default=None, description="当前/最近一次加工产品类型（用于计算换型）")
    current_task_id: str | None = Field(default=None, description="当前正在加工的任务 ID")
    unavailable_windows: list[TimeWindowSchema] = Field(
        default_factory=list,
        description="故障停机或计划维护不可用时间窗列表",
    )
