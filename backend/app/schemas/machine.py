"""产线设备数字孪生资源 Pydantic Schema。

【调用方】`app/database/repositories/resource_repo.py`、`app/api/_runtime_bridge.py`、仿真/智能体/算法模块与前端产线总览。
"""

from pydantic import BaseModel, ConfigDict, Field
from app.core.constants import MachineStatus
from app.schemas.common import TimeWindowSchema


class MachineSchema(BaseModel):
    """单台物理设备的完整数字孪生状态与能力契约模型。

    【为什么比数据库主表多了 `process_ids` 和 `processing_times`？】
    数据库中设备与工序能力拆存在 `machines` 和 `machine_processes` 两张表；
    而上层调度算法和 DeviceAgent 在选机台、算工时、做投标报价时希望直接拿到“这台机器能干哪些工序、各自单件耗时多少”，
    所以 `ResourceRepository._to_machine_schema` 会帮上层把两张表折叠成这一个完整视图对象。
    """

    model_config = ConfigDict(from_attributes=True)

    # 设备业务编码（如 M001~M008）
    machine_id: str = Field(..., min_length=1, description="设备 ID，如 M001")
    # 设备类型名称（如 CNC / WELD / ASSEMBLY）
    machine_type: str = Field(..., min_length=1, description="设备类型，如 CNC/WELD/ASSEMBLY")
    # 本机台支持加工的所有工序编号集合（C02 设备-工序能力约束依据）
    process_ids: list[str] = Field(default_factory=list, description="具备加工能力的工序 ID 列表")
    # 各工序单件标准加工耗时字典，例如 {"P001": 1.2, "P002": 1.8}，单位：仿真分钟/件
    processing_times: dict[str, float] = Field(
        default_factory=dict,
        description="各兼容工序单件标准加工时间映射 {process_id: 分钟/件}",
    )
    # 当前设备实时运行状态（IDLE / BUSY / DOWN / MAINTENANCE）
    status: MachineStatus = Field(default=MachineStatus.IDLE, description="当前设备状态")
    # 下次最早释放可用的仿真时刻（单位：分钟）
    available_time: float = Field(default=0.0, ge=0.0, description="设备下次最早可用仿真分钟")
    # 当前机台夹具停留在哪种产品型号上，用于下个任务判定换模时间（C04 依据）
    current_product_type: str | None = Field(default=None, description="当前/最近一次加工产品类型（用于计算换型）")
    # 若当前为 BUSY 状态，此处记录正在加工的任务编号
    current_task_id: str | None = Field(default=None, description="当前正在加工的任务 ID")
    # 设备不可用时间窗口列表（包含计划内维修窗口以及运行期突发故障造成的 DOWN 停机窗，C08 依据）
    unavailable_windows: list[TimeWindowSchema] = Field(
        default_factory=list,
        description="故障停机或计划维护不可用时间窗列表",
    )
