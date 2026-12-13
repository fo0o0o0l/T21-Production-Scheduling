"""多 Agent 通信与合同网协商公共 Schema。

调用方：app/api/agents.py、app/database/repositories/agent_event_repo.py、agents/。
"""

from pydantic import BaseModel, ConfigDict, Field
from app.core.constants import AgentRole, MessageType


class AgentMessageSchema(BaseModel):
    """Agent 间标准通信消息结构；给合同网日志落库（AgentEventRepository）与前端协商中心展示使用。"""

    model_config = ConfigDict(from_attributes=True)

    message_id: str = Field(..., min_length=1, description="消息 ID，如 MSG0001")
    sender: str = Field(..., min_length=1, description="发送方 Agent ID")
    receiver: str = Field(..., min_length=1, description="接收方 Agent ID")
    message_type: MessageType = Field(..., description="CFP/PROPOSE/ACCEPT/REJECT/INFORM/FAILURE")
    task_id: str | None = Field(default=None, description="关联任务 ID")
    payload: dict = Field(default_factory=dict, description="消息内容载荷")
    simulation_time: float = Field(..., ge=0.0, description="发送时的仿真时间（分钟）")


class AgentStatusSchema(BaseModel):
    """Agent 监控视图状态描述；给 /api/v1/simulation/overview 与前端 Agent 卡片使用。"""

    agent_id: str
    role: AgentRole
    entity_id: str | None = Field(default=None, description="绑定的订单或设备业务 ID")
    status: str = "ACTIVE"
    last_active_time: float = 0.0
    summary: str = ""


class BidProposalSchema(BaseModel):
    """设备 Agent 针对任务的投标报价（PROPOSE 载荷）；给合同网 evaluate_bid 与优化器筛选使用。"""

    device_agent_id: str
    machine_id: str
    task_id: str
    feasible: bool = True
    estimated_start_time: float = Field(..., ge=0.0)
    estimated_end_time: float = Field(..., ge=0.0)
    estimated_setup_time: float = Field(default=0.0, ge=0.0)
    assigned_worker_ids: list[str] = Field(default_factory=list)
    bid_score: float = Field(default=0.0, description="设备局部评标得分（供全局优化参考）")
    reason: str = ""


class MaterialCheckResultSchema(BaseModel):
    """物料 Agent 对任务物料齐套性的核查结果；给 check_materials 返回使用。"""

    feasible: bool
    earliest_available_time: float = Field(default=0.0, ge=0.0)
    shortage_details: list[str] = Field(default_factory=list)


class AgentContextSchema(BaseModel):
    """多 Agent 协商上下文快照；给 create_agent_context 与多 Agent 协同调度使用。"""

    simulation_time: float = 0.0
    agents: list[AgentStatusSchema] = Field(default_factory=list)
    message_count: int = 0
