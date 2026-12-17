"""公共 Pydantic v2 数据契约（Schema）统一出口模块。

【模块定位 — 为什么所有 Schema 集中在 `schemas/` 并在此统一导出？】
1. 本项目 5 名组员并行开发（A 写数据底座、B 写仿真、C 写多智能体、D 写优化算法、E 写 API 与前端），
   所有跨模块传递的字典/对象都必须严格遵守同一套 Pydantic 数据契约；
2. 任何成员只需写 `from app.schemas import OrderSchema, ScheduleResultSchema`，就能直接拿到
   带自动类型检查、区间校验与 JSON 序列化的强类型对象，避免字典 key 拼错导致联调崩溃。

【调用方】全系统各模块（`services/`、`repositories/`、`api/`、`simulation/`、`agents/`、`algorithms/`、`experiments/`）。
"""

from app.schemas.agent import (
    AgentContextSchema,
    AgentMessageSchema,
    AgentStatusSchema,
    BidAwardSchema,
    BidProposalSchema,
    FailureAlertPayloadSchema,
    MaterialCheckResultSchema,
    TaskBidTraceSchema,
)
from app.schemas.common import ApiResponse, ChangeoverRuleSchema, TimeWindowSchema
from app.schemas.event import (
    DisturbanceEventSchema,
    EventInjectionResultSchema,
    MachineFailurePayloadSchema,
    MaterialShortagePayloadSchema,
    NewOrderPayloadSchema,
)
from app.schemas.experiment import ExperimentConfigSchema, ExperimentRecordSchema
from app.schemas.machine import MachineSchema
from app.schemas.material import MaterialArrivalSchema, MaterialSchema
from app.schemas.order import OrderCreateSchema, OrderSchema
from app.schemas.process import MaterialRequirementSchema, ProcessStepSchema
from app.schemas.schedule import (
    BenchmarkCaseSchema,
    ConstraintViolationSchema,
    ObjectiveValuesSchema,
    ParetoPointSchema,
    RescheduleComparisonSchema,
    ResourceSnapshotSchema,
    ScheduleResultSchema,
    SimulationConfigSchema,
    SimulationStateSchema,
    TaskSchema,
)
from app.schemas.worker import WorkerSchema

# 对外公开的全部 36 个核心 Pydantic 契约模型
__all__ = [
    "ApiResponse",
    "TimeWindowSchema",
    "ChangeoverRuleSchema",
    "OrderCreateSchema",
    "OrderSchema",
    "MaterialRequirementSchema",
    "ProcessStepSchema",
    "MachineSchema",
    "MaterialArrivalSchema",
    "MaterialSchema",
    "WorkerSchema",
    "NewOrderPayloadSchema",
    "MachineFailurePayloadSchema",
    "MaterialShortagePayloadSchema",
    "DisturbanceEventSchema",
    "EventInjectionResultSchema",
    "AgentMessageSchema",
    "AgentStatusSchema",
    "FailureAlertPayloadSchema",
    "BidProposalSchema",
    "BidAwardSchema",
    "TaskBidTraceSchema",
    "MaterialCheckResultSchema",
    "AgentContextSchema",
    "TaskSchema",
    "ConstraintViolationSchema",
    "ObjectiveValuesSchema",
    "ParetoPointSchema",
    "ScheduleResultSchema",
    "ResourceSnapshotSchema",
    "SimulationConfigSchema",
    "SimulationStateSchema",
    "RescheduleComparisonSchema",
    "BenchmarkCaseSchema",
    "ExperimentConfigSchema",
    "ExperimentRecordSchema",
]
