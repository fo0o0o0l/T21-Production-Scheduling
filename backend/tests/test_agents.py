# -*- coding: utf-8 -*-
"""成员 C —— 多 Agent 与合同网模块独立单元测试（规范 §7.2 / §3.1）。

【测试目标】
1. 五个强类型入口均可独立调用并返回契约对象；
2. 四类 Agent 依据孪生状态正确实例化（每个订单/每台设备各一个 Agent）；
3. 合同网完整跑通 CFP→PROPOSE→ACCEPT/REJECT→INFORM，消息数量与角色匹配；
4. 模块只依赖 A 公共契约 + 注入的 optimizer_fn，不依赖 D/B/database，独立 pytest 通过。

【运行命令】
    cd backend && pytest tests/test_agents.py -q
"""

from __future__ import annotations

from app.agents import (
    MessageBus,
    build_agents_from_state,
    check_materials,
    create_agent_context,
    evaluate_bid,
    negotiate_and_optimize,
    send_message,
)
from app.core.constants import AgentRole, AlgorithmType, MessageType
from app.schemas import (
    AgentMessageSchema,
    ObjectiveValuesSchema,
    ResourceSnapshotSchema,
    ScheduleResultSchema,
    SimulationStateSchema,
    TaskSchema,
)


def _make_state(benchmark_case) -> SimulationStateSchema:
    """用基准算例构造只读孪生状态快照（C 模块的标准输入）。"""
    r = benchmark_case.resources
    return SimulationStateSchema(
        simulation_time=0.0,
        machines=r.machines,
        orders=benchmark_case.orders,
        tasks=[],
        materials=r.materials,
        workers=r.workers,
    )


def _stub_optimizer(tasks, state, candidate_bids=None, config=None) -> ScheduleResultSchema:
    """测试替身优化器：给每个任务原样指派一台可行设备并构造最小合法方案。

    真实场景中该参数由成员 D 的 optimize 注入；这里用 stub 保证 C 模块独立可测。
    """
    machine_by_process: dict[str, str] = {}
    for m in state.machines:
        for pid in m.process_ids:
            machine_by_process.setdefault(pid, m.machine_id)
    out_tasks: list[TaskSchema] = []
    for t in tasks:
        out_tasks.append(t.model_copy(update={"machine_id": machine_by_process.get(t.process_id, t.machine_id)}))
    obj = ObjectiveValuesSchema(
        on_time_delivery_rate=100.0,
        machine_utilization=50.0,
        changeover_count=0,
        total_setup_time=0.0,
        makespan=100.0,
    )
    return ScheduleResultSchema(
        schedule_id="SCH_STUB",
        algorithm=AlgorithmType.GA_CONTRACT_NET,
        feasible=True,
        assert_passed=True,
        objective_values=obj,
        tasks=out_tasks,
        runtime_seconds=0.01,
    )


def _sample_tasks(benchmark_case, n: int = 3) -> list[TaskSchema]:
    """取前 n 个订单的首道工序作为待协商任务。"""
    route = {(r.product_type, r.sequence_no): r for r in benchmark_case.resources.process_routes}
    tasks: list[TaskSchema] = []
    for o in benchmark_case.orders[:n]:
        step = route[(o.product_type, 1)]
        tasks.append(
            TaskSchema(
                task_id=f"{o.order_id}-S1",
                order_id=o.order_id,
                product_type=o.product_type,
                process_id=step.process_id,
                sequence_no=1,
                setup_time=0.0,
                processing_time=5.0,
                start_time=0.0,
                end_time=5.0,
            )
        )
    return tasks


def test_create_agent_context(benchmark_case):
    """入口一：由状态构造四类 Agent 上下文，订单/设备 Agent 数量与快照一致。"""
    state = _make_state(benchmark_case)
    grouped = build_agents_from_state(state)
    assert len(grouped[AgentRole.ORDER.value]) == len(state.orders)
    assert len(grouped[AgentRole.DEVICE.value]) == len(state.machines)
    assert len(grouped[AgentRole.MATERIAL.value]) == 1
    assert len(grouped[AgentRole.SCHEDULER.value]) == 1

    context = create_agent_context(state)
    assert context.simulation_time == 0.0
    assert len(context.agents) == len(state.orders) + len(state.machines) + 2


def test_message_bus_and_send_message():
    """入口二：消息总线自动编号、日志留存与按接收方/类型检索。"""
    bus = MessageBus()
    msg = AgentMessageSchema(
        message_id="AUTO",
        sender=AgentRole.SCHEDULER.value,
        receiver="AGENT_DEVICE_M001",
        message_type=MessageType.CFP,
        task_id="O001-S1",
        simulation_time=0.0,
    )
    registered = send_message(msg, bus)
    assert registered.message_id == "MSG0001"
    assert bus.message_count == 1
    assert len(bus.by_task("O001-S1")) == 1
    assert bus.type_counts()[MessageType.CFP.value] == 1


def test_evaluate_bid(benchmark_case):
    """入口三：设备 Agent 投标，具备工艺能力且未故障的设备给出可行标书。"""
    state = _make_state(benchmark_case)
    task = _sample_tasks(benchmark_case, n=1)[0]
    machine = next(m for m in state.machines if task.process_id in m.process_ids)
    bid = evaluate_bid(
        device_agent_id=f"AGENT_DEVICE_{machine.machine_id}",
        task=task,
        machine=machine,
        workers=state.workers,
    )
    assert bid.machine_id == machine.machine_id
    assert bid.task_id == task.task_id
    assert bid.feasible is True
    assert bid.estimated_end_time >= bid.estimated_start_time >= 0.0


def test_check_materials(benchmark_case):
    """入口四：物料 Agent 齐套检查，基准算例期初库存充足则返回可行。"""
    step = benchmark_case.resources.process_routes[0]
    result = check_materials(
        requirements=step.material_requirements,
        quantity=7,
        materials=benchmark_case.resources.materials,
    )
    assert result.feasible is True
    assert result.earliest_available_time >= 0.0


def test_negotiate_and_optimize_contract_net(benchmark_case):
    """入口五：合同网全流程，验证 CFP/PROPOSE/ACCEPT/REJECT/INFORM 均产生且方案可返回。"""
    state = _make_state(benchmark_case)
    tasks = _sample_tasks(benchmark_case, n=3)
    schedule, messages = negotiate_and_optimize(tasks, state, _stub_optimizer)

    assert isinstance(schedule, ScheduleResultSchema)
    assert len(schedule.tasks) == len(tasks)
    types = [m.message_type.value for m in messages]
    assert MessageType.CFP.value in types
    assert MessageType.PROPOSE.value in types
    assert MessageType.ACCEPT.value in types
    assert MessageType.INFORM.value in types
    # 校验四类 Agent 均已产生真实协商轨迹（订单提报 + 物料核查 + 设备招标报价）
    senders = {m.sender for m in messages}
    assert any(s.startswith("AGENT_ORDER_") for s in senders)
    assert "AGENT_MATERIAL" in senders
    assert any(s.startswith("AGENT_DEVICE_") for s in senders)
    assert "AGENT_SCHEDULER" in senders
    # 每个任务都会给兼容设备发 CFP 与 PROPOSE，消息总量应正向增长
    assert len(messages) >= len(tasks) * 2
