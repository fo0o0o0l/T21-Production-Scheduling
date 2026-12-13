"""调度任务、目标指标、约束断言、Pareto 前沿、仿真快照及重调度对比公共 Schema。

调用方：app/api/simulation.py、scheduling.py、events.py、simulation/、algorithms/、repositories/。
"""

from pydantic import BaseModel, ConfigDict, Field
from app.core.constants import AlgorithmType, TaskStatus
from app.schemas.common import ChangeoverRuleSchema
from app.schemas.event import DisturbanceEventSchema
from app.schemas.machine import MachineSchema
from app.schemas.material import MaterialSchema
from app.schemas.order import OrderSchema
from app.schemas.process import ProcessStepSchema
from app.schemas.worker import WorkerSchema


class TaskSchema(BaseModel):
    """生产任务及排产结果明细契约模型；给甘特图、调度结果、仿真任务队列与约束校验器使用。"""

    model_config = ConfigDict(from_attributes=True)

    task_id: str = Field(..., min_length=1, description="任务 ID，如 T001")
    order_id: str = Field(..., min_length=1, description="所属订单 ID")
    product_type: str = Field(..., min_length=1, description="产品类型")
    process_id: str = Field(..., min_length=1, description="工序 ID")
    sequence_no: int = Field(..., ge=1, description="工艺序号")
    machine_id: str | None = Field(default=None, description="分配设备 ID")
    worker_ids: list[str] = Field(default_factory=list, description="分配人员 ID 列表")
    setup_time: float = Field(default=0.0, ge=0.0, description="换型耗时（仿真分钟）")
    processing_time: float = Field(..., gt=0.0, description="加工耗时（仿真分钟）")
    start_time: float | None = Field(default=None, ge=0.0, description="计划/实际开始分钟")
    end_time: float | None = Field(default=None, ge=0.0, description="计划/实际结束分钟")
    status: TaskStatus = Field(default=TaskStatus.WAITING, description="任务状态")


class ConstraintViolationSchema(BaseModel):
    """单条硬约束违反描述（C01 ~ C10）；给 validate_schedule 校验器与前端断言徽章使用。"""

    rule_id: str = Field(..., description="约束编号 C01~C10")
    rule_name: str = Field(..., description="约束名称")
    task_id: str | None = Field(default=None, description="涉及任务 ID")
    detail: str = Field(..., description="具体违反原因")


class ObjectiveValuesSchema(BaseModel):
    """多目标调度与仿真绩效评价指标（第 1.3 节统一口径）；给方案评分、对比面板与实验使用。"""

    on_time_delivery_rate: float = Field(..., ge=0.0, le=100.0, description="按期交付率（%）")
    machine_utilization: float = Field(..., ge=0.0, le=100.0, description="设备利用率（%）")
    changeover_count: int = Field(..., ge=0, description="换型次数")
    total_setup_time: float = Field(..., ge=0.0, description="累计换型时间（分钟）")
    makespan: float = Field(..., ge=0.0, description="最大完工时间（分钟）")
    weighted_score: float = Field(default=0.0, description="综合加权目标值")


class ParetoPointSchema(BaseModel):
    """Pareto 前沿非支配解点；给多目标优化返回及前端 ParetoChart 交互切换使用。"""

    point_id: str
    objectives: ObjectiveValuesSchema
    tasks: list[TaskSchema]


class ScheduleResultSchema(BaseModel):
    """调度算法与重调度统一返回结构；给 /api/v1/scheduling/*、ScheduleRepository 与前端调度页使用。"""

    schedule_id: str = Field(..., min_length=1, description="调度方案 ID，如 SCH001")
    algorithm: AlgorithmType = Field(..., description="使用的调度算法")
    feasible: bool = Field(..., description="是否全部满足硬约束")
    assert_passed: bool = Field(..., description="是否通过自动断言校验")
    objective_values: ObjectiveValuesSchema
    tasks: list[TaskSchema] = Field(default_factory=list)
    pareto_front: list[ParetoPointSchema] = Field(default_factory=list)
    violations: list[ConstraintViolationSchema] = Field(default_factory=list)
    runtime_seconds: float = Field(..., ge=0.0, description="算法真实墙钟耗时（秒）")


class ResourceSnapshotSchema(BaseModel):
    """调度与校验所需的完整产线资源快照；给 ResourceRepository.load_resource_snapshot、算法与仿真使用。"""

    current_time: float = Field(default=0.0, ge=0.0, description="当前仿真时刻（分钟）")
    machines: list[MachineSchema] = Field(default_factory=list)
    process_routes: list[ProcessStepSchema] = Field(default_factory=list)
    changeover_rules: list[ChangeoverRuleSchema] = Field(default_factory=list)
    materials: list[MaterialSchema] = Field(default_factory=list)
    workers: list[WorkerSchema] = Field(default_factory=list)


class SimulationConfigSchema(BaseModel):
    """仿真初始化输入配置；给仿真模块 create_simulation 入口使用。"""

    seed: int = 42
    orders: list[OrderSchema] = Field(default_factory=list)
    resources: ResourceSnapshotSchema = Field(default_factory=ResourceSnapshotSchema)


class SimulationStateSchema(BaseModel):
    """仿真器对外提供的只读数字孪生状态快照；给 /api/v1/simulation/state 与 WebSocket 推送使用。"""

    simulation_time: float = Field(..., ge=0.0, description="当前仿真时钟（分钟）")
    machines: list[MachineSchema] = Field(default_factory=list)
    orders: list[OrderSchema] = Field(default_factory=list)
    tasks: list[TaskSchema] = Field(default_factory=list)
    materials: list[MaterialSchema] = Field(default_factory=list)
    workers: list[WorkerSchema] = Field(default_factory=list)


class RescheduleComparisonSchema(BaseModel):
    """扰动重调度前后对比完整结构；给 POST /api/v1/events/inject 与前端 RescheduleDiffPanel 使用。"""

    event: DisturbanceEventSchema
    before_schedule_id: str
    after_schedule: ScheduleResultSchema
    before_metrics: ObjectiveValuesSchema
    after_metrics: ObjectiveValuesSchema
    delta_metrics: dict[str, float] = Field(
        default_factory=dict,
        description="指标变化差值（如 on_time_diff, utilization_diff, changeover_diff, makespan_diff）",
    )
    affected_task_ids: list[str] = Field(default_factory=list, description="变更或受影响任务 ID 列表")
    reschedule_seconds: float = Field(..., ge=0.0, description="本次重调度真实墙钟耗时（秒，目标 <= 5.0）")


class BenchmarkCaseSchema(BaseModel):
    """统一基准算例持久化与跨模块共享格式；给 generate_data.py、init_database.py 与 pytest 夹具使用。"""

    case_name: str = "T21_BENCHMARK_CASE"
    seed: int = 42
    orders: list[OrderSchema]
    resources: ResourceSnapshotSchema
    sample_events: list[DisturbanceEventSchema] = Field(default_factory=list)
