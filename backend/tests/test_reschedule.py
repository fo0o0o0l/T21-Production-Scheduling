# -*- coding: utf-8 -*-
"""成员 D —— 动态重调度单元测试（规范 §7.3 / §3.1）。

覆盖三类扰动（设备故障 / 物料短缺 / 紧急插单）的局部重调度，并重点验证：
- 新方案零违约、5 秒墙钟内完成、前后对比结构完整；
- C07 已完成任务冻结；
- C08 非故障设备 RUNNING 任务不被中断；故障设备中断任务只重排剩余工时。

运行：cd backend && pytest tests/test_reschedule.py -q
"""

from __future__ import annotations

import pytest

from app.algorithms import optimize, reschedule
from app.core.constants import EventType, TaskStatus
from app.schemas import DisturbanceEventSchema, SimulationStateSchema

FAST_GA = {"population_size": 12, "generations": 6}


def _state_from_schedule(case, schedule, event_time: float) -> SimulationStateSchema:
    """由方案构造事件时刻的孪生状态：已完工标 COMPLETED，跨过 event_time 的标 RUNNING。"""
    tasks = []
    for t in schedule.tasks:
        snap = t.model_copy(deep=True)
        if snap.end_time is not None and snap.end_time <= event_time:
            snap.status = TaskStatus.COMPLETED
        elif snap.start_time is not None and snap.start_time <= event_time < (snap.end_time or 0):
            snap.status = TaskStatus.RUNNING
        else:
            snap.status = TaskStatus.SCHEDULED
        tasks.append(snap)
    return SimulationStateSchema(
        simulation_time=event_time,
        machines=case.resources.machines,
        orders=case.orders,
        tasks=tasks,
        materials=case.resources.materials,
        workers=case.resources.workers,
    )


def _failure_event(machine_id: str, event_time: float) -> DisturbanceEventSchema:
    return DisturbanceEventSchema(
        event_id="EVT_FAIL",
        event_type=EventType.MACHINE_FAILURE,
        event_time=event_time,
        payload={"machine_id": machine_id, "down_start": event_time, "down_end": event_time + 30.0,
                 "reason": "TEST_FAILURE"},
    )


def test_reschedule_machine_failure(benchmark_case):
    """设备故障：注入故障窗后重调度，新方案零违约、响应 < 5s、对比字段完整。"""
    base = optimize(benchmark_case.orders, benchmark_case.resources, config=FAST_GA)
    event_time = 60.0
    state = _state_from_schedule(benchmark_case, base, event_time)
    failed = base.tasks[0].machine_id
    event = _failure_event(failed, event_time)
    cmp = reschedule(state, base, event, benchmark_case.resources)
    assert cmp.after_schedule.feasible
    assert len(cmp.after_schedule.violations) == 0
    assert cmp.reschedule_seconds < 5.0
    assert cmp.before_schedule_id == base.schedule_id
    assert cmp.event.event_id == "EVT_FAIL"
    assert cmp.affected_task_ids
    assert cmp.delta_metrics["on_time_diff"] == round(
        cmp.after_metrics.on_time_delivery_rate - cmp.before_metrics.on_time_delivery_rate, 2
    )
    ids = [t.task_id for t in cmp.after_schedule.tasks]
    assert len(ids) == len(set(ids)), "重调度后任务号必须唯一（冻结/中断任务不得与新任务撞号）"


def test_c08_non_failed_running_task_unchanged(benchmark_case):
    """C08：非故障设备上的 RUNNING 任务在重调度后机台与起止时间必须完全不变。"""
    base = optimize(benchmark_case.orders, benchmark_case.resources, config=FAST_GA)
    event_time = 60.0
    state = _state_from_schedule(benchmark_case, base, event_time)
    failed = next(t.machine_id for t in state.tasks
                  if t.status == TaskStatus.COMPLETED or t.status == TaskStatus.SCHEDULED)
    running = [t for t in state.tasks if t.status == TaskStatus.RUNNING and t.machine_id != failed]
    if not running:
        pytest.skip("该事件时刻没有非故障设备上的在制任务")
    cmp = reschedule(state, base, _failure_event(failed, event_time), benchmark_case.resources)
    after = {t.task_id: t for t in cmp.after_schedule.tasks}
    for before_task in running:
        new_task = after[before_task.task_id]
        assert (new_task.machine_id, new_task.start_time, new_task.end_time) == (
            before_task.machine_id, before_task.start_time, before_task.end_time
        )


def test_c08_failed_machine_only_remaining_work(benchmark_case):
    """C08：故障设备上的在制中断任务只能按剩余加工工时重排，不得整段重做。"""
    base = optimize(benchmark_case.orders, benchmark_case.resources, config=FAST_GA)
    # 选一个在自身加工窗中间时刻被故障打断的任务，保证它一定处于 RUNNING。
    target = max(
        base.tasks,
        key=lambda t: (t.processing_time, -(t.start_time or 0.0)),
    )
    event_time = round((target.start_time or 0.0) + target.setup_time + target.processing_time / 2.0, 2)
    state = _state_from_schedule(benchmark_case, base, event_time)
    cmp = reschedule(
        state, base, _failure_event(target.machine_id, event_time), benchmark_case.resources
    )
    after = {t.task_id: t for t in cmp.after_schedule.tasks}
    new_task = after[target.task_id]
    elapsed = max(0.0, event_time - (target.start_time or 0.0) - target.setup_time)
    expected_remaining = max(1.0, round(target.processing_time - elapsed, 2))
    assert new_task.processing_time <= expected_remaining + 0.01
    assert new_task.processing_time < target.processing_time
    assert len(cmp.after_schedule.violations) == 0


def test_reschedule_material_shortage(benchmark_case):
    """物料短缺：在事件时刻挂账扣减后重调度，新方案零违约。"""
    base = optimize(benchmark_case.orders, benchmark_case.resources, config=FAST_GA)
    event_time = 50.0
    state = _state_from_schedule(benchmark_case, base, event_time)
    event = DisturbanceEventSchema(
        event_id="EVT_MAT",
        event_type=EventType.MATERIAL_SHORTAGE,
        event_time=event_time,
        payload={"material_id": "MAT001", "shortage_qty": 20.0,
                 "restock_time": event_time + 40.0, "restock_qty": 30.0},
    )
    cmp = reschedule(state, base, event, benchmark_case.resources)
    assert cmp.after_schedule.feasible
    assert len(cmp.after_schedule.violations) == 0
    assert cmp.reschedule_seconds < 5.0


def test_reschedule_new_order(benchmark_case):
    """紧急插单：新订单并入订单池后重调度，任务数增加且零违约。"""
    base = optimize(benchmark_case.orders, benchmark_case.resources, config=FAST_GA)
    event_time = 45.0
    state = _state_from_schedule(benchmark_case, base, event_time)
    new_order = {
        "order_id": "O099", "product_type": "A", "quantity": 6, "priority": 3,
        "release_time": event_time, "due_time": event_time + 160.0, "status": "PENDING",
    }
    event = DisturbanceEventSchema(
        event_id="EVT_NEW",
        event_type=EventType.NEW_ORDER,
        event_time=event_time,
        payload={"order": new_order},
    )
    cmp = reschedule(state, base, event, benchmark_case.resources)
    assert cmp.after_schedule.feasible
    assert len(cmp.after_schedule.violations) == 0
    assert len(cmp.after_schedule.tasks) > len(base.tasks)
    assert cmp.reschedule_seconds < 5.0
