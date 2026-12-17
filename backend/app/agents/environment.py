# -*- coding: utf-8 -*-
"""成员 C —— 多 Agent 合同网模块的五个强类型公共入口（规范 §7.2）。

【五个入口一览】
1. create_agent_context      由孪生状态实例化四类 Agent 并返回上下文
2. send_message              投递标准报文并记录可追溯协商日志
3. evaluate_bid              设备 Agent 校验工艺/故障/人员并生成 PROPOSE 投标
4. check_materials           物料 Agent 核查库存与在途到货，返回最早齐套时间
5. negotiate_and_optimize    SchedulerAgent 组织 CFP→PROPOSE→ACCEPT/REJECT 并调用优化器

【分层边界】
只依赖 A 公共契约（schemas/constants）与本包的 MessageBus / 四类 Agent；
全局调度求解通过 ``optimizer_fn`` 依赖注入（成员 D 的 optimize 等），本模块不实现调度算法、
不操作数据库、不修改 SimPy 内核状态。

【合同网协议流程（negotiate_and_optimize）】
    SchedulerAgent --CFP 广播--> 每台兼容 DeviceAgent
    DeviceAgent    --PROPOSE---> SchedulerAgent（投标报价）
    SchedulerAgent --ACCEPT----> 中标设备（每个任务选中的 machine_id）
    SchedulerAgent --REJECT----> 未中标设备
    SchedulerAgent --INFORM----> 优化器产出最终方案后广播进度
    最终返回 (ScheduleResultSchema, 全部协商消息日志)
"""

from __future__ import annotations

import inspect
from typing import Callable

from app.agents.message_bus import AUTO_MESSAGE_ID, MessageBus
from app.agents.negotiators import (
    DeviceAgent,
    MaterialAgent,
    build_agent_context_from_state,
    build_agents_from_state,
)
from app.core.constants import (
    AGENT_MATERIAL_ID,
    AGENT_SCHEDULER_ID,
    MessageType,
    make_device_agent_id,
    make_order_agent_id,
)
from app.schemas import (
    AgentContextSchema,
    AgentMessageSchema,
    BidProposalSchema,
    MachineSchema,
    MaterialCheckResultSchema,
    MaterialRequirementSchema,
    MaterialSchema,
    ScheduleResultSchema,
    SimulationStateSchema,
    TaskSchema,
    WorkerSchema,
)


def create_agent_context(state: SimulationStateSchema) -> AgentContextSchema:
    """根据孪生状态快照实例化 Order/Device/Material/Scheduler 四类 Agent 并返回上下文。

    为每个订单、每台设备分别建立 Agent 实例；物料与调度中心为单例。返回的上下文包含
    全部 Agent 状态摘要，可直接供前端多智能体协同中心渲染角色卡片。

    :param state: 当前数字孪生状态快照。
    :return: 多智能体运行上下文 AgentContextSchema。
    """
    return build_agent_context_from_state(state)


def send_message(message: AgentMessageSchema, bus: MessageBus) -> AgentMessageSchema:
    """投递一条标准合同网报文并记录到总线日志（保证协商过程可追溯、可回放）。

    :param message: 遵循 FIPA 合同网语义的标准报文。
    :param bus: 目标消息总线。
    :return: 已登记（可能自动补号）的报文。
    """
    return bus.send(message)


def evaluate_bid(
    device_agent_id: str,
    task: TaskSchema,
    machine: MachineSchema,
    workers: list[WorkerSchema],
    setup_map: dict[tuple[str, str], float] | None = None,
) -> BidProposalSchema:
    """设备 Agent 校验工艺能力、故障窗、人员技能与预计完工时间并生成 PROPOSE 标书。

    ``device_agent_id`` 仅用于标书回执标识，实际设备对象由 ``machine`` 提供；
    该入口是 contract net 中"设备投标"环节的强类型封装，供优化器收集候选集。

    :param device_agent_id: 投标设备 Agent ID（如 AGENT_DEVICE_M001）。
    :param task: 待投标的工序任务。
    :param machine: 该设备的最新状态与能力快照。
    :param workers: 当前产线全部工人。
    :param setup_map: 可选序列相关换型矩阵。
    :return: 标准投标报价单。
    """
    agent = DeviceAgent(machine_id=machine.machine_id, machine=machine, agent_id=device_agent_id)
    return agent.evaluate_bid(task, workers, setup_map=setup_map)


def check_materials(
    requirements: list[MaterialRequirementSchema],
    quantity: int,
    materials: list[MaterialSchema],
    now: float = 0.0,
) -> MaterialCheckResultSchema:
    """物料 Agent 核查当前库存与在途到货时间，返回最早齐套时刻。

    :param requirements: 工序的 BOM 定额列表。
    :param quantity: 订单批量（单件定额 × 批量 = 总需求）。
    :param materials: 全部物料台账快照。
    :param now: 当前仿真时刻。
    :return: 物料齐套检查结果。
    """
    return MaterialAgent(materials=materials).check(requirements, quantity, now=now)


def _call_optimizer(
    optimizer_fn: Callable,
    tasks: list[TaskSchema],
    state: SimulationStateSchema,
    candidate_bids: dict[str, list[BidProposalSchema]] | None,
    config: dict | None,
) -> ScheduleResultSchema:
    """以兼容多种签名的方式调用注入的优化器（依赖注入适配层）。

    【为什么要适配签名？】成员 D 的 ``optimize(orders, resources, candidate_bids, config)``
    与测试里的 stub 优化器参数名可能不同。本函数用 ``inspect.signature`` 按参数名精确注入，
    使 C 与 D 通过契约解耦：C 只承诺传入"任务、状态、候选标书、配置"四类语义参数。

    :raises TypeError: 优化器返回值不是 ScheduleResultSchema 时抛出明确错误。
    """
    params = inspect.signature(optimizer_fn).parameters
    kwargs: dict = {}
    # orders / resources：D 的 optimize 需要真实订单与资源快照；从 state 派生。
    if "orders" in params:
        kwargs["orders"] = list(state.orders)
    if "resources" in params:
        resources = getattr(state, "_resources_snapshot", None)
        if resources is None:
            from app.schemas import ResourceSnapshotSchema

            resources = ResourceSnapshotSchema(
                current_time=state.simulation_time,
                machines=state.machines,
                materials=state.materials,
                workers=state.workers,
            )
        kwargs["resources"] = resources
    if "tasks" in params:
        kwargs["tasks"] = tasks
    if "state" in params:
        kwargs["state"] = state
    if "candidate_bids" in params:
        kwargs["candidate_bids"] = candidate_bids
    if "config" in params:
        kwargs["config"] = config

    # 位置参数兜底：若优化器是 f(tasks, state) 这类简洁签名且无上述关键参数名，按顺序传入。
    if not kwargs:
        result = optimizer_fn(tasks, state)
    else:
        result = optimizer_fn(**kwargs)
    if not isinstance(result, ScheduleResultSchema):
        raise TypeError("optimizer_fn 必须返回 ScheduleResultSchema")
    return result


def negotiate_and_optimize(
    tasks: list[TaskSchema],
    state: SimulationStateSchema,
    optimizer_fn: Callable,
    config: dict | None = None,
) -> tuple[ScheduleResultSchema, list[AgentMessageSchema]]:
    """SchedulerAgent 执行完整合同网协商，调用全局优化器并下发 ACCEPT/REJECT。

    【详细流程】
    1. 从状态构造四类 Agent 与消息总线；
    2. 对每道工序，找出能加工它的设备 Agent 并广播 CFP 招标；
    3. 每台兼容设备用 DeviceAgent.evaluate_bid 生成 PROPOSE 投标并回传；
    4. 汇总候选标书 ``candidate_bids`` 交给注入的 optimizer_fn 做全局优化；
    5. 依据优化结果的每个任务 machine_id，对中标设备发 ACCEPT、其余发 REJECT；
    6. 广播 INFORM 汇报最终方案已生成；返回 (方案, 全部协商日志)。

    【依赖注入约定】optimizer_fn 由调用方提供（通常是成员 D 的 optimize），
    C 模块不直接 import D，从而满足"模块独立可测"的规范要求。

    :param tasks: 待协商的工序任务集合。
    :param state: 当前孪生状态（含设备/人员/物料/订单）。
    :param optimizer_fn: 全局优化器可调用对象，需返回 ScheduleResultSchema。
    :param config: 透传给优化器的可选配置字典。
    :return: (最优调度方案, 本次协商产生的全部消息日志)。
    """
    grouped = build_agents_from_state(state)
    device_agents: list[DeviceAgent] = grouped["DEVICE"]
    material_agent: MaterialAgent = grouped["MATERIAL"][0]
    scheduler: object = grouped["SCHEDULER"][0]
    bus: MessageBus = getattr(scheduler, "bus", MessageBus())

    machine_by_id = {d.machine_id: d.machine for d in device_agents}
    order_by_id = {o.order_id: o for o in state.orders}
    workers: list[WorkerSchema] = list(state.workers)
    setup_map = getattr(state, "_setup_map", None)
    resources = getattr(state, "_resources_snapshot", None)
    route_map = (
        {(r.product_type, r.sequence_no): r for r in resources.process_routes}
        if resources is not None and getattr(resources, "process_routes", None)
        else {}
    )

    # 步骤 1~2：OrderAgent 提交订单工序需求 -> MaterialAgent 核查库存与在途补货齐套情况。
    seen_orders: dict[str, list[TaskSchema]] = {}
    for t in tasks:
        seen_orders.setdefault(t.order_id, []).append(t)

    for oid, o_tasks in seen_orders.items():
        first_task = o_tasks[0]
        order = order_by_id.get(oid)
        bus.send(
            AgentMessageSchema(
                message_id=AUTO_MESSAGE_ID,
                sender=make_order_agent_id(oid),
                receiver=AGENT_SCHEDULER_ID,
                message_type=MessageType.INFORM,
                task_id=first_task.task_id,
                payload={
                    "stage": "ORDER_REQUEST",
                    "order_id": oid,
                    "product_type": order.product_type if order else first_task.product_type,
                    "quantity": order.quantity if order else 1,
                    "due_time": order.due_time if order else None,
                    "priority": order.priority if order else 1,
                    "step_count": len(o_tasks),
                },
                simulation_time=state.simulation_time,
            )
        )
        reqs: list[MaterialRequirementSchema] = []
        for t in o_tasks:
            step = route_map.get((t.product_type, t.sequence_no))
            if step and step.material_requirements:
                reqs.extend(step.material_requirements)
        qty = order.quantity if order else 1
        mat_res = material_agent.check(reqs, qty, now=state.simulation_time)
        bus.send(
            AgentMessageSchema(
                message_id=AUTO_MESSAGE_ID,
                sender=AGENT_MATERIAL_ID,
                receiver=AGENT_SCHEDULER_ID,
                message_type=MessageType.INFORM,
                task_id=first_task.task_id,
                payload={
                    "stage": "MATERIAL_CHECK",
                    "order_id": oid,
                    "feasible": mat_res.feasible,
                    "earliest_available_time": mat_res.earliest_available_time,
                    "shortages": mat_res.shortage_details,
                    "material_ids": sorted({r.material_id for r in reqs}),
                },
                simulation_time=state.simulation_time,
            )
        )

    # 步骤 3：广播 CFP 招标并收集每台兼容设备 Agent 的 PROPOSE 候选标书。
    candidate_bids: dict[str, list[BidProposalSchema]] = {}
    for task in tasks:
        compatible = [d for d in device_agents if d.can_process(task.process_id)]
        bus.broadcast(
            sender=AGENT_SCHEDULER_ID,
            receivers=[d.agent_id for d in compatible],
            message_type=MessageType.CFP,
            task_id=task.task_id,
            payload={"process_id": task.process_id, "product_type": task.product_type},
            simulation_time=state.simulation_time,
        )
        bids: list[BidProposalSchema] = []
        for device in compatible:
            bid = device.evaluate_bid(task, workers, setup_map=setup_map)
            bids.append(bid)
            bus.send(
                AgentMessageSchema(
                    message_id=AUTO_MESSAGE_ID,
                    sender=device.agent_id,
                    receiver=AGENT_SCHEDULER_ID,
                    message_type=MessageType.PROPOSE,
                    task_id=task.task_id,
                    payload=bid.model_dump(mode="json"),
                    simulation_time=state.simulation_time,
                )
            )
        candidate_bids[task.task_id] = bids

    # 步骤 4：调用注入的全局优化器产出最优方案。
    schedule = _call_optimizer(optimizer_fn, tasks, state, candidate_bids, config)

    # 步骤 5：根据优化结果的设备指派下发 ACCEPT / REJECT（优先按 task_id 匹配，兜底按 (order_id, sequence_no) 对齐）。
    task_by_id = {t.task_id: t for t in schedule.tasks}
    task_by_step = {(t.order_id, t.sequence_no): t for t in schedule.tasks}
    for task in tasks:
        compatible = [d for d in device_agents if d.can_process(task.process_id)]
        matched = task_by_id.get(task.task_id) or task_by_step.get((task.order_id, task.sequence_no))
        winner = matched.machine_id if matched is not None else None
        for device in compatible:
            if device.machine_id == winner and matched is not None:
                mtype = MessageType.ACCEPT
                award_payload = {
                    "stage": "TASK_AWARDED",
                    "machine_id": device.machine_id,
                    "start_time": matched.start_time,
                    "end_time": matched.end_time,
                    "setup_time": matched.setup_time,
                    "worker_ids": list(matched.worker_ids),
                }
            else:
                mtype = MessageType.REJECT
                award_payload = {
                    "stage": "BID_REJECTED",
                    "machine_id": device.machine_id,
                    "winner_machine_id": winner,
                }
            bus.send(
                AgentMessageSchema(
                    message_id=AUTO_MESSAGE_ID,
                    sender=AGENT_SCHEDULER_ID,
                    receiver=device.agent_id,
                    message_type=mtype,
                    task_id=task.task_id,
                    payload=award_payload,
                    simulation_time=state.simulation_time,
                )
            )

    # 步骤 6：广播 INFORM，汇报最终方案已经生成并可下发。
    bus.broadcast(
        sender=AGENT_SCHEDULER_ID,
        receivers=[make_device_agent_id(mid) for mid in machine_by_id],
        message_type=MessageType.INFORM,
        payload={
            "stage": "SCHEDULE_DISPATCHED",
            "schedule_id": schedule.schedule_id,
            "task_count": len(schedule.tasks),
        },
        simulation_time=state.simulation_time,
    )
    return schedule, bus.messages()
