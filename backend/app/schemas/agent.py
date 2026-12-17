"""多智能体（Multi-Agent）通信协议、状态视图与合同网竞标公共 Pydantic Schema 模块。

【调用方】`app/database/repositories/agent_event_repo.py`、`app/api/simulation.py`、`_runtime_bridge.py` 及后续成员 C 的 `agents/` 模块。
"""

from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.core.constants import AGENT_SCHEDULER_ID, AgentRole, FailureType, MessageType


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
    # 所属调度轮次 ID（对应 schedule_plans.schedule_id，用于把同一轮 CFP→PROPOSE→ACCEPT 报文归组追溯）
    schedule_id: str | None = Field(default=None, description="所属调度轮次 ID（schedule_plans.schedule_id）")
    # 关联的任务 ID（如 O001-S1，全局广播类通知可为 None）
    task_id: str | None = Field(default=None, description="关联任务 ID")
    # 报文扩展参数（如报价完工时间、换模时长、物料缺口等）
    payload: dict = Field(default_factory=dict, description="消息内容载荷")
    # 消息产生时的仿真时钟时刻（仿真分钟）
    simulation_time: float = Field(..., ge=0.0, description="发送时的仿真时间（分钟）")


class FailureAlertPayloadSchema(BaseModel):
    """`FAILURE` 告警报文的标准载荷：设备故障或物料短缺时由来源 Agent 上报调度中枢。

    【给谁用】`AgentMessageSchema.payload`（`message_type=FAILURE`）、前端多智能体协同中心告警高亮、
    后续成员 C 的 Agent 故障/缺料上报逻辑。
    """

    # 告警来源 Agent ID（如 AGENT_DEVICE_M001 / AGENT_MATERIAL）
    source_agent: str = Field(..., min_length=1, description="来源 Agent ID")
    # 告警接收方（默认且推荐为全局调度中枢 AGENT_SCHEDULER）
    target_agent: str = Field(default=AGENT_SCHEDULER_ID, min_length=1, description="目标调度中枢 Agent ID")
    # 告警类别：MACHINE_FAILURE（设备故障）/ MATERIAL_SHORTAGE（物料短缺）
    failure_type: FailureType = Field(..., description="故障类型")
    # 受该告警影响、需要重排或中断的工序任务 ID（无具体任务时可为 None）
    affected_task_id: str | None = Field(default=None, description="受影响任务 ID")
    # 告警事件发生的仿真时刻（分钟）
    event_time: float = Field(..., ge=0.0, description="事件发生仿真时间（分钟）")
    # 人类可读的故障/缺料原因
    reason: str = Field(..., min_length=1, description="告警原因")
    # 设备故障时必填的机台 ID
    machine_id: str | None = Field(default=None, description="故障设备 ID（MACHINE_FAILURE 必填）")
    # 物料短缺时必填的物料 ID
    material_id: str | None = Field(default=None, description="短缺物料 ID（MATERIAL_SHORTAGE 必填）")

    @model_validator(mode="after")
    def validate_alert_target(self) -> "FailureAlertPayloadSchema":
        """模型后置校验：设备故障必须给出 `machine_id`，物料短缺必须给出 `material_id`。"""
        if self.failure_type == FailureType.MACHINE_FAILURE and not self.machine_id:
            raise ValueError("设备故障告警必须提供 machine_id")
        if self.failure_type == FailureType.MATERIAL_SHORTAGE and not self.material_id:
            raise ValueError("物料短缺告警必须提供 material_id")
        return self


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


class BidAwardSchema(BaseModel):
    """调度中枢对单条投标的 ACCEPT/REJECT 裁决明细（中标/落选追踪粒度到机台）。

    【给谁用】合同网 ACCEPT/REJECT 报文载荷、`TaskBidTraceSchema.awards`、前端单工序竞标明细。
    """

    # 被裁决的工序任务 ID
    task_id: str = Field(..., min_length=1, description="竞标任务 ID")
    # 被裁决的设备机台 ID
    machine_id: str = Field(..., min_length=1, description="投标机台 ID")
    # 是否中标（True=ACCEPT，False=REJECT）
    awarded: bool = Field(..., description="是否中标")
    # 该机台投标时的预计完工时刻（仿真分钟）
    estimated_end_time: float = Field(..., ge=0.0, description="预计完工时间（分钟）")
    # 该机台投标时的换型耗时（分钟）
    estimated_setup_time: float = Field(default=0.0, ge=0.0, description="换型耗时（分钟）")
    # 该机台投标得分（供全局优化排序）
    bid_score: float = Field(default=0.0, description="投标得分")
    # 该机台投标是否可行
    feasible: bool = Field(default=True, description="投标是否可行")
    # 中标或落选的具体原因
    decision_reason: str = Field(default="", description="中标/落选原因")


class TaskBidTraceSchema(BaseModel):
    """单工序竞标全链路追踪：汇总一次 CFP 下的全部 PROPOSE 投标与最终 ACCEPT/REJECT 裁决。

    【给谁用】前端单工序竞标详情面板、Agent 协商回放与契约测试；不改变既有协商流程。
    """

    # 被追踪的工序任务 ID
    task_id: str = Field(..., min_length=1, description="竞标任务 ID")
    # 该工序对应的工序编号（可选，如 P001）
    process_id: str | None = Field(default=None, description="工序 ID")
    # 本轮 CFP 收到的全部 PROPOSE 投标明细
    proposals: list[BidProposalSchema] = Field(default_factory=list, description="PROPOSE 投标明细")
    # 调度中枢下发的全部 ACCEPT/REJECT 裁决明细
    awards: list[BidAwardSchema] = Field(default_factory=list, description="ACCEPT/REJECT 裁决明细")
    # 最终中标机台 ID（无可行投标时为 None）
    winner_machine_id: str | None = Field(default=None, description="中标机台 ID")


class MaterialCheckResultSchema(BaseModel):
    """物料 Agent（`AGENT_MATERIAL`）响应齐套核查后返回的结果。"""

    # 在给定目标时间点是否物料齐套可投产
    feasible: bool
    # 若当前暂缺但未来有补货，返回物料凑齐的最早仿真时刻（分钟）
    earliest_available_time: float = Field(default=0.0, ge=0.0)
    # 核查时点的现有可用库存数量（默认 0.0，由 Agent 实现后填充）
    stock_quantity: float = Field(default=0.0, ge=0.0, description="现有库存数量")
    # 核查时点已下单但尚未到库的在途数量（默认 0.0，由 Agent 实现后填充）
    in_transit_quantity: float = Field(default=0.0, ge=0.0, description="在途数量")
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
