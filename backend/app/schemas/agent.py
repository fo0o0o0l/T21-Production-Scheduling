"""多智能体（Multi-Agent）通信协议、状态视图与合同网竞标公共 Pydantic Schema 模块。

【调用方】`app/database/repositories/agent_event_repo.py`、`app/api/simulation.py`、`_runtime_bridge.py` 及后续成员 C 的 `agents/` 模块。
"""

from pydantic import BaseModel, ConfigDict, Field
from app.core.constants import AgentRole, MessageType


class AgentMessageSchema(BaseModel):
    """多智能体之间点对点或广播通信的标准报文格式（遵循 FIPA Contract Net 合同网协议语义）。

    【给谁用】`AgentEventRepository.save_messages_bulk` / `list_messages`、前端多智能体协同中心时间线。
    """

    model_config = ConfigDict(from_attributes=True)

    # 消息唯一编码（如 MSG-0001）
    message_id: str = Field(..., min_length=1, description="消息 ID，如 MSG0001")
    # 发送方 Agent ID（使用 constants.py 规范：如 AGENT_SCHEDULER / AGENT_DEVICE_M001）
    sender: str = Field(..., min_length=1, description="发送方 Agent ID")
    # 接收方 Agent ID
    receiver: str = Field(..., min_length=1, description="接收方 Agent ID")
    # 交互原语类型：CFP(招标) / PROPOSE(投标) / ACCEPT(中标) / REJECT(淘汰) / INFORM(汇报) / FAILURE(告警)
    message_type: MessageType = Field(..., description="CFP/PROPOSE/ACCEPT/REJECT/INFORM/FAILURE")
    # 关联的任务 ID（如 O001-S1，全局广播类通知可为 None）
    task_id: str | None = Field(default=None, description="关联任务 ID")
    # 报文扩展参数（如报价完工时间、换模时长、物料缺口等）
    payload: dict = Field(default_factory=dict, description="消息内容载荷")
    # 消息产生时的仿真时钟时刻（仿真分钟）
    simulation_time: float = Field(..., ge=0.0, description="发送时的仿真时间（分钟）")


class AgentStatusSchema(BaseModel):
    """单个 Agent 实例的运行时健康状态摘要（供前端多智能体监控页面卡片展示）。"""

    # Agent 实例唯一 ID
    agent_id: str
    # 所属四类核心角色（ORDER / DEVICE / MATERIAL / SCHEDULER）
    role: AgentRole
    # 所代理的底层实体业务 ID（设备 Agent 对应 machine_id，订单 Agent 对应 order_id）
    entity_id: str | None = Field(default=None, description="绑定的订单或设备业务 ID")
    # 当前运行状态（ACTIVE / WAITING / BUSY / ALERT）
    status: str = "ACTIVE"
    # 最近一次发出/处理消息的仿真时刻（分钟）
    last_active_time: float = 0.0
    # 面向人类的简短当前职责或动作摘要（如“已承接 6 项任务，当前负载 78%”）
    summary: str = ""


class BidProposalSchema(BaseModel):
    """设备 Agent 响应招标（CFP）时返回的标准投标报价单（PROPOSE 报文核心数据结构）。

    【合同网工作流】调度器发出 CFP 后，所有具备该工序加工能力的设备各自算出一份 `BidProposalSchema`，
    供全局优化算法筛选最优胜出者。
    """

    # 投标设备 Agent ID（如 AGENT_DEVICE_M001）
    device_agent_id: str
    # 物理机台 ID（如 M001）
    machine_id: str
    # 所竞标的工序任务 ID
    task_id: str
    # 该设备在当前状态下是否可承接此任务（若完全故障停机且超期限则可标为 False）
    feasible: bool = True
    # 本机台预测最早可开工时刻（已综合前序完成、换模、停机避让与人员）
    estimated_start_time: float = Field(..., ge=0.0)
    # 本机台预测完工时刻
    estimated_end_time: float = Field(..., ge=0.0)
    # 若改派本机台需付出的换模切换时长（分钟）
    estimated_setup_time: float = Field(default=0.0, ge=0.0)
    # 本机台建议搭配的操作工人 ID 列表
    assigned_worker_ids: list[str] = Field(default_factory=list)
    # 设备局部启发式综合评标得分（越低/越高按优化器约定排序，供全局优化剪枝）
    bid_score: float = Field(default=0.0, description="设备局部评标得分（供全局优化参考）")
    # 报价附加说明或不可行时的拒标原因
    reason: str = ""


class MaterialCheckResultSchema(BaseModel):
    """物料 Agent（`AGENT_MATERIAL`）响应齐套核查后返回的结果。"""

    # 在给定目标时间点是否物料齐套可投产
    feasible: bool
    # 若当前暂缺但未来有补货，返回物料凑齐的最早仿真时刻（分钟）
    earliest_available_time: float = Field(default=0.0, ge=0.0)
    # 存在物料缺口时的具体缺料描述列表
    shortage_details: list[str] = Field(default_factory=list)


class AgentContextSchema(BaseModel):
    """多智能体系统运行上下文环境快照（供协调中枢汇总 Agent 规模与通信量）。"""

    # 当前仿真时钟
    simulation_time: float = 0.0
    # 在线注册的所有 Agent 状态清单
    agents: list[AgentStatusSchema] = Field(default_factory=list)
    # 系统自启动以来累计产生的合同网通信总条数
    message_count: int = 0
