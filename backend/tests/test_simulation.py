# -*- coding: utf-8 -*-
"""成员 B —— 数字孪生仿真模块独立单元测试（规范 §7.1 / §3.1）。

【测试目标】
1. 五个强类型入口（create/apply/run/get/inject）均可独立调用并返回契约对象；
2. SimPy 离散事件引擎真实推进仿真时钟、按计划占用设备与工人并完成工序；
3. 三类扰动事件（设备故障 / 物料短缺 / 紧急插单）均能正确改写孪生状态并上报受影响任务；
4. 仿真模块不依赖 agents / algorithms / database，可单独运行 pytest 通过。

【运行命令】
    cd backend && pytest tests/test_simulation.py -q
"""

from __future__ import annotations

import pytest

from app.core.constants import AlgorithmType, EventType, TaskStatus
from app.schemas import (
    DisturbanceEventSchema,
    ObjectiveValuesSchema,
    OrderSchema,
    ScheduleResultSchema,
    SimulationConfigSchema,
    TaskSchema,
)
from app.simulation import (
    apply_schedule,
    create_simulation,
    get_simulation_state,
    inject_simulation_event,
    run_simulation,
)


def _build_machine_worker_index(case):
    """按工序 ID 建立"可加工设备"与"具备技能的工人"索引，供测试构造合法任务。"""
    machine_by_process: dict[str, str] = {}
    worker_by_skill: dict[str, str] = {}
    for m in case.resources.machines:
        for pid in m.process_ids:
            machine_by_process.setdefault(pid, m.machine_id)
    for w in case.resources.workers:
        for skill in w.skill_types:
            worker_by_skill.setdefault(skill, w.worker_id)
    return machine_by_process, worker_by_skill


def _build_simple_schedule(case, max_tasks: int = 6) -> ScheduleResultSchema:
    """构造一份合法的基准排程（工序不重叠、设备与工人能力匹配）作为仿真输入。

    这里只做"测试夹具的数据准备"，不实现任何调度算法（那属于成员 D 职责）：
    顺序取前若干订单的首道工序，按全局单调递增的起始时刻排布，保证设备/人员无冲突。
    """
    machine_by_process, worker_by_skill = _build_machine_worker_index(case)
    order_by_id = {o.order_id: o for o in case.orders}
    route_by_key = {(r.product_type, r.sequence_no): r for r in case.resources.process_routes}

    tasks: list[TaskSchema] = []
    clock = 0.0
    for order in case.orders:
        if len(tasks) >= max_tasks:
            break
        step = route_by_key[(order.product_type, 1)]
        machine_id = machine_by_process.get(step.process_id)
        worker_id = worker_by_skill.get(step.required_skill)
        assert machine_id and worker_id, "基准算例应提供兼容设备与技能工人"
        proc_time = 5.0
        start = max(clock, order.release_time)
        tasks.append(
            TaskSchema(
                task_id=f"{order.order_id}-S1",
                order_id=order.order_id,
                product_type=order.product_type,
                process_id=step.process_id,
                sequence_no=1,
                machine_id=machine_id,
                worker_ids=[worker_id],
                setup_time=0.0,
                processing_time=proc_time,
                start_time=start,
                end_time=round(start + proc_time, 4),
                status=TaskStatus.SCHEDULED,
            )
        )
        clock = start + proc_time

    obj = ObjectiveValuesSchema(
        on_time_delivery_rate=100.0,
        machine_utilization=50.0,
        changeover_count=0,
        total_setup_time=0.0,
        makespan=clock,
    )
    return ScheduleResultSchema(
        schedule_id="SCH_TEST",
        algorithm=AlgorithmType.FIFO,
        feasible=True,
        assert_passed=True,
        objective_values=obj,
        tasks=tasks,
        runtime_seconds=0.01,
    )


def test_full_simulation_pipeline(benchmark_case):
    """贯通五个入口：创建 -> 下发 -> 推进 -> 读状态，验证 SimPy 真实推进。"""
    config = SimulationConfigSchema(
        seed=42,
        orders=benchmark_case.orders,
        resources=benchmark_case.resources,
    )
    sim = create_simulation(config)
    schedule = _build_simple_schedule(benchmark_case)
    receipt = apply_schedule(sim, schedule)
    assert receipt["accepted"] is True
    assert receipt["task_count"] == len(schedule.tasks)

    state0 = get_simulation_state(sim)
    assert state0.simulation_time == 0.0
    assert len(state0.machines) >= 8
    assert len(state0.orders) >= 1

    # 推进到所有任务完工之后，验证任务由 SCHEDULED 转为 COMPLETED。
    horizon = max((t.end_time or 0.0) for t in schedule.tasks) + 5.0
    state1 = run_simulation(sim, until=horizon)
    assert state1.simulation_time == pytest.approx(horizon, abs=0.01)
    completed = [t for t in state1.tasks if t.status == TaskStatus.COMPLETED]
    assert len(completed) == len(schedule.tasks), "推进到计划完工后全部工序应完成"
    assert any(o.status.value in ("PROCESSING", "COMPLETED") for o in state1.orders)


def test_machine_failure_injection(benchmark_case):
    """设备故障事件：写入不可用窗并把该时段占用设备的任务标记为受影响。"""
    config = SimulationConfigSchema(seed=42, orders=benchmark_case.orders, resources=benchmark_case.resources)
    sim = create_simulation(config)
    schedule = _build_simple_schedule(benchmark_case)
    apply_schedule(sim, schedule)
    target = schedule.tasks[0]

    # 故障窗覆盖目标任务的加工区间，才算真正"影响"到它。
    down_start = float(target.start_time)
    down_end = down_start + 3.0
    event = DisturbanceEventSchema(
        event_id="EVT_FAIL_1",
        event_type=EventType.MACHINE_FAILURE,
        event_time=0.0,
        payload={
            "machine_id": target.machine_id,
            "down_start": down_start,
            "down_end": down_end,
            "reason": "TEST_SPINDLE_DOWN",
        },
    )
    result = inject_simulation_event(sim, event)
    assert result.accepted is True
    assert target.task_id in result.affected_task_ids

    # 推进到故障窗内，目标设备应显示 DOWN。
    state = run_simulation(sim, until=down_start + 1.0)
    machine = next(m for m in state.machines if m.machine_id == target.machine_id)
    assert machine.status.value == "DOWN"


def test_material_shortage_injection(benchmark_case):
    """物料短缺事件：在事件时刻挂账库存扣减，验收理回执。"""
    config = SimulationConfigSchema(seed=42, orders=benchmark_case.orders, resources=benchmark_case.resources)
    sim = create_simulation(config)
    apply_schedule(sim, _build_simple_schedule(benchmark_case))
    event = DisturbanceEventSchema(
        event_id="EVT_MAT_1",
        event_type=EventType.MATERIAL_SHORTAGE,
        event_time=0.0,
        payload={"material_id": "MAT001", "shortage_qty": 10.0, "restock_time": 50.0, "restock_qty": 20.0},
    )
    result = inject_simulation_event(sim, event)
    assert result.accepted is True
    assert result.event_id == "EVT_MAT_1"


def test_new_order_injection(benchmark_case):
    """紧急插单事件：把新订单并入订单池，订单数增加。"""
    config = SimulationConfigSchema(seed=42, orders=benchmark_case.orders, resources=benchmark_case.resources)
    sim = create_simulation(config)
    apply_schedule(sim, _build_simple_schedule(benchmark_case))
    new_order = OrderSchema(
        order_id="O099",
        product_type="A",
        quantity=10,
        priority=3,
        release_time=45.0,
        due_time=155.0,
    )
    event = DisturbanceEventSchema(
        event_id="EVT_NEW_1",
        event_type=EventType.NEW_ORDER,
        event_time=45.0,
        payload={"order": new_order.model_dump(mode="json")},
    )
    result = inject_simulation_event(sim, event)
    assert result.accepted is True
    assert any(o.order_id == "O099" for o in sim.orders)


def test_runtime_payload_bridge(benchmark_case):
    """接入点校验：导出真实仿真载荷，供 A/E 替换 RuntimeBridge 过渡实现。"""
    config = SimulationConfigSchema(seed=42, orders=benchmark_case.orders, resources=benchmark_case.resources)
    sim = create_simulation(config)
    apply_schedule(sim, _build_simple_schedule(benchmark_case))
    payload = sim.to_runtime_payload()
    assert payload["data_mode"] == "real_simulation"
    assert "state" in payload and "simulation_time" in payload
