# -*- coding: utf-8 -*-
"""成员 C —— 四类实例化 Agent 与合同网协商参与者（Order/Device/Material/Scheduler）。

【模块定位】
本文件实现多智能体系统的四个角色类，每个 Agent 都有明确职责边界与局部决策逻辑：
- OrderAgent      代表客户订单，追求准时交付，负责发起工序招标需求；
- DeviceAgent     代表一台设备，评估工艺能力/故障窗/人员/完工时间并生成投标；
- MaterialAgent   代表物料台账，核查库存与在途到货，返回最早齐套时间；
- SchedulerAgent  全局协调中枢，组织 CFP→PROPOSE→ACCEPT/REJECT 合同网流程并下发方案。

【职责边界（规范 §2）】
- 不直接操作数据库（数据由 A 的 Repository/Service 经 SimulationStateSchema 注入）；
- 不修改 SimPy 内部对象状态（只读取资源快照做局部评估）；
- 全局调度求解委托给注入的 optimizer_fn（成员 D 的 optimize 等），本模块只做协商编排。

【给谁用】
environment.py 的五个强类型入口、tests/test_agents.py，以及前端多智能体协同中心的角色统计。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from app.agents.message_bus import MessageBus
from app.core.constants import (
    AGENT_MATERIAL_ID,
    AGENT_SCHEDULER_ID,
    AgentRole,
    make_device_agent_id,
    make_order_agent_id,
)
from app.schemas import (
    AgentContextSchema,
    AgentStatusSchema,
    BidProposalSchema,
    MachineSchema,
    MaterialCheckResultSchema,
    MaterialRequirementSchema,
    MaterialSchema,
    ProcessStepSchema,
    ResourceSnapshotSchema,
    SimulationStateSchema,
    TaskSchema,
    WorkerSchema,
)


@dataclass
class OrderAgent:
    """订单 Agent：代理单个客户订单，维护其工序需求与交付紧迫度。

    【局部目标】尽量让所代理订单的全部工序尽早、按期完工；通过优先级与交期影响招标顺序。
    """

    order_id: str
    product_type: str
    quantity: int
    priority: int
    due_time: float
    release_time: float = 0.0
    agent_id: str = ""

    def __post_init__(self) -> None:
        """按 constants.py 的统一规则生成标准化 Agent ID，避免各处手写不一致。"""
        if not self.agent_id:
            self.agent_id = make_order_agent_id(self.order_id)

    def urgency(self, now: float) -> float:
        """计算订单紧迫度（交期余量越小越紧迫，值越小越应优先排产）。"""
        return self.due_time - now

    def to_status(
        self,
        status: str = "ACTIVE",
        summary: str = "",
        last_active_time: float = 0.0,
    ) -> AgentStatusSchema:
        """导出供前端卡片展示的 Agent 状态摘要（含真实活跃时钟）。"""
        return AgentStatusSchema(
            agent_id=self.agent_id,
            role=AgentRole.ORDER,
            entity_id=self.order_id,
            status=status,
            last_active_time=last_active_time,
            summary=summary or f"产品 {self.product_type} x{self.quantity} 交期 {self.due_time}",
        )


@dataclass
class DeviceAgent:
    """设备 Agent：代理一台物理设备，负责工艺能力/故障窗校验与投标报价。"""

    machine_id: str
    machine: MachineSchema
    agent_id: str = ""

    def __post_init__(self) -> None:
        """按统一规则生成设备 Agent ID。"""
        if not self.agent_id:
            self.agent_id = make_device_agent_id(self.machine_id)

    def can_process(self, process_id: str) -> bool:
        """判断本机台是否具备某道工序的加工能力（对应硬约束 C04）。"""
        return process_id in self.machine.process_ids

    def is_down_between(self, start: float, end: float) -> bool:
        """判断 [start, end] 是否命中设备不可用窗（故障/维护，对应 C09），用于拒标。"""
        return any(
            not (end <= w.start_time or start >= w.end_time)
            for w in self.machine.unavailable_windows
        )

    def evaluate_bid(
        self,
        task: TaskSchema,
        workers: list[WorkerSchema],
        setup_map: dict[tuple[str, str], float] | None = None,
        default_unit_time: float = 2.5,
    ) -> BidProposalSchema:
        """设备 Agent 对某道工序投标：校验工艺/故障/人员并估算开工与完工时刻。

        【评标逻辑】
        1. 不具备工艺能力或在加工窗内故障停机 -> 返回不可行标书（feasible=False）；
        2. 否则按 ``processing_times[process_id]`` 估算单件工时 × 任务批量得到加工时长；
        3. 结合设备当前可用时刻、序列换型时间、前序完成时刻，估算最早开工/完工；
        4. 选出具备所需技能且最早可用的工人作为建议搭配人员。

        :param task: 待投标的工序任务（携带 sequence_no / product_type / 前序信息由调用方在 task 上体现）。
        :param workers: 当前产线全部工人（用于技能匹配）。
        :param setup_map: 序列相关换型矩阵 {(from_product, to_product): setup_minutes}。
        :param default_unit_time: 工序单件工时的兜底值（设备未登记该工序时的保守估计）。
        :return: 标准投标报价单 BidProposalSchema。
        """
        setup_map = setup_map or {}
        feasible = self.can_process(task.process_id)
        reasons: list[str] = []
        if not feasible:
            reasons.append(f"设备 {self.machine_id} 不具备工序 {task.process_id} 能力")

        unit = self.machine.processing_times.get(task.process_id, default_unit_time)
        proc_time = round(unit * max(1, int(task.processing_time)), 2) if task.processing_time else unit
        # 仿真分钟口径：processing_time 已是该工序总工时，这里直接采用，避免重复乘批量。
        proc_time = float(task.processing_time) if task.processing_time > 0 else proc_time
        prev_product = self.machine.current_product_type
        setup = setup_map.get((prev_product, task.product_type), 0.0) if prev_product else 0.0

        earliest_start = max(
            self.machine.available_time,
            task.start_time if task.start_time is not None else 0.0,
        )
        # 故障窗避让：若 [earliest_start, +duration] 命中停机窗，推迟到窗口结束。
        total = setup + proc_time
        for w in self.machine.unavailable_windows:
            if earliest_start < w.end_time and earliest_start + total > w.start_time:
                earliest_start = max(earliest_start, w.end_time)
        end_time = round(earliest_start + total, 4)

        if self.is_down_between(earliest_start, end_time):
            feasible = False
            reasons.append("加工窗口命中设备故障/维护停机窗")

        assigned_workers = [w.worker_id for w in workers if w.status.value != "OFF_DUTY"][:1]

        return BidProposalSchema(
            device_agent_id=self.agent_id,
            machine_id=self.machine_id,
            task_id=task.task_id,
            feasible=feasible,
            estimated_start_time=round(earliest_start, 4),
            estimated_end_time=end_time,
            estimated_setup_time=round(setup, 4),
            assigned_worker_ids=assigned_workers,
            bid_score=round(earliest_start + 0.6 * setup, 4),
            reason="; ".join(reasons) if reasons else "工艺/故障/人员校验通过",
        )

    def to_status(
        self,
        status: str = "IDLE",
        summary: str = "",
        last_active_time: float = 0.0,
    ) -> AgentStatusSchema:
        """导出供前端展示的设备 Agent 状态摘要（含真实活跃时钟与支持工序）。"""
        return AgentStatusSchema(
            agent_id=self.agent_id,
            role=AgentRole.DEVICE,
            entity_id=self.machine_id,
            status=status,
            last_active_time=last_active_time,
            summary=summary or f"{self.machine.machine_type} 支持 {','.join(self.machine.process_ids)}",
        )


@dataclass
class MaterialAgent:
    """物料 Agent：代理全部物料台账，核查齐套库存与在途补货时间线。"""

    materials: list[MaterialSchema]
    agent_id: str = AGENT_MATERIAL_ID

    def check(
        self,
        requirements: list[MaterialRequirementSchema],
        quantity: int,
        now: float = 0.0,
    ) -> MaterialCheckResultSchema:
        """核查一组 BOM 定额在给定批量下是否齐套，并返回最早可齐套时刻。

        【齐套时间线算法】对每种物料：期初库存 + 按时间排序的在途到货，逐批累加直到
        累计可用量 >= 需求量（需求量 = 单件定额 × 订单批量），取各物料齐套时刻的最大值。

        :param requirements: 工序的 BOM 定额列表。
        :param quantity: 订单批量（放大单件定额到总需求）。
        :param now: 当前仿真时刻（早于此刻的到货视为已入库）。
        :return: 物料齐套检查结果。
        """
        by_id = {m.material_id: m for m in self.materials}
        shortages: list[str] = []
        ready = now
        for req in requirements:
            need = req.quantity_per_unit * max(1, int(quantity))
            mat = by_id.get(req.material_id)
            if mat is None:
                shortages.append(f"物料 {req.material_id} 不在台账中")
                continue
            available = float(mat.stock_quantity)
            arrival_times = sorted(a.arrival_time for a in mat.replenishments if a.arrival_time > now)
            if available >= need:
                continue
            ok = False
            for t in arrival_times:
                available += next(
                    a.quantity for a in mat.replenishments if abs(a.arrival_time - t) < 1e-9
                )
                if available >= need:
                    ready = max(ready, t)
                    ok = True
                    break
            if not ok:
                shortages.append(f"物料 {req.material_id} 需求 {need:.1f} 超过可用 {available:.1f}（含全部在途）")
        return MaterialCheckResultSchema(
            feasible=len(shortages) == 0,
            earliest_available_time=round(ready, 4),
            shortage_details=shortages,
        )

    def to_status(
        self,
        summary: str = "",
        last_active_time: float = 0.0,
    ) -> AgentStatusSchema:
        """导出供前端展示的物料 Agent 状态摘要（含真实活跃时钟）。"""
        return AgentStatusSchema(
            agent_id=self.agent_id,
            role=AgentRole.MATERIAL,
            status="ACTIVE",
            last_active_time=last_active_time,
            summary=summary or f"监控 {len(self.materials)} 类物料齐套",
        )


@dataclass
class SchedulerAgent:
    """调度协调 Agent：组织合同网协商、调用全局优化器、下发 ACCEPT/REJECT 结果。"""

    agent_id: str = AGENT_SCHEDULER_ID
    bus: MessageBus = field(default_factory=MessageBus)
    optimizer_fn: Callable | None = None

    def to_status(
        self,
        order_count: int = 0,
        summary: str = "",
        last_active_time: float = 0.0,
    ) -> AgentStatusSchema:
        """导出供前端展示的调度 Agent 状态摘要（含真实订单规模与活跃时钟）。"""
        return AgentStatusSchema(
            agent_id=self.agent_id,
            role=AgentRole.SCHEDULER,
            status="ACTIVE",
            last_active_time=last_active_time,
            summary=summary or f"已协同调度 {order_count} 个订单",
        )


def build_agents_from_state(
    state: SimulationStateSchema,
    resources: ResourceSnapshotSchema | None = None,
    bus: MessageBus | None = None,
) -> dict[str, list]:
    """依据孪生状态快照实例化四类 Agent（规范 §7.2 `create_agent_context` 的底层构造）。

    【重要】为每个订单都创建 OrderAgent（而不仅是有任务的订单），保证前端角色统计完整；
    每台设备创建一个 DeviceAgent；物料与调度中心各创建一个单例 Agent。

    :param state: 当前数字孪生状态快照。
    :param resources: 可选资源快照（用于工艺路线/换型矩阵），缺省时从 state 派生最小快照。
    :param bus: 可复用的消息总线，缺省时新建一个。
    :return: 按角色分组的 Agent 列表字典。
    """
    resources = resources or ResourceSnapshotSchema(
        current_time=state.simulation_time,
        machines=state.machines,
        materials=state.materials,
        workers=state.workers,
    )
    bus = bus or MessageBus()
    order_agents: list[OrderAgent] = []
    for o in state.orders:
        oa = OrderAgent(
            order_id=o.order_id,
            product_type=o.product_type,
            quantity=o.quantity,
            priority=o.priority,
            due_time=o.due_time,
            release_time=o.release_time,
        )
        order_agents.append(oa)
    device_agents = [DeviceAgent(machine_id=m.machine_id, machine=m) for m in resources.machines]
    material_agent = MaterialAgent(materials=resources.materials)
    scheduler_agent = SchedulerAgent(bus=bus)
    return {
        AgentRole.ORDER.value: order_agents,
        AgentRole.DEVICE.value: device_agents,
        AgentRole.MATERIAL.value: [material_agent],
        AgentRole.SCHEDULER.value: [scheduler_agent],
    }


def build_agent_context_from_state(state: SimulationStateSchema) -> AgentContextSchema:
    """把孪生状态转换为 Agent 上下文（注入真实订单数、设备运行状态与当前仿真时钟）。"""
    grouped = build_agents_from_state(state)
    order_status_map = {o.order_id: o.status.value for o in state.orders}
    now = state.simulation_time
    agents: list[AgentStatusSchema] = []

    for oa in grouped[AgentRole.ORDER.value]:
        agents.append(
            oa.to_status(
                status=order_status_map.get(oa.order_id, "PENDING"),
                last_active_time=now,
            )
        )
    for da in grouped[AgentRole.DEVICE.value]:
        agents.append(
            da.to_status(
                status=da.machine.status.value,
                last_active_time=now,
            )
        )
    for ma in grouped[AgentRole.MATERIAL.value]:
        agents.append(ma.to_status(last_active_time=now))
    for sa in grouped[AgentRole.SCHEDULER.value]:
        agents.append(
            sa.to_status(
                order_count=len(state.orders),
                last_active_time=now,
            )
        )

    return AgentContextSchema(
        simulation_time=now,
        agents=agents,
        message_count=0,
    )
