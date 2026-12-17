# -*- coding: utf-8 -*-
"""成员 D —— C01~C10 十项硬约束独立校验与自动断言单元测试（规范 §7.3 / §11）。

每条约束都故意构造一个冲突样例，断言校验器能精确检出对应 rule_id；
同时保留合法方案 0 违约、assert_schedule_valid 抛出异常的回归用例。

运行：cd backend && pytest tests/test_constraints.py -q
"""

from __future__ import annotations

import pytest

from app.algorithms import assert_schedule_valid, optimize, run_fifo, validate_schedule
from app.algorithms.constraints import validate_constraints
from app.core.constants import TaskStatus
from app.schemas import TimeWindowSchema


def _base(case):
    """用快速 FIFO 生成合法方案，返回 (结果, 深拷贝任务列表)。"""
    result = run_fifo(case.orders, case.resources)
    return result, [t.model_copy(deep=True) for t in result.tasks]


def _rule_ids(violations) -> set[str]:
    return {v.rule_id for v in violations}


def test_valid_schedule_zero_violations(benchmark_case):
    """合法方案：十项约束全过、违约清单为空。"""
    r = optimize(benchmark_case.orders, benchmark_case.resources,
                 config={"seed": 42, "population_size": 8, "generations": 4})
    v = validate_constraints(r.tasks, benchmark_case.orders, benchmark_case.resources)
    assert v == []
    assert_schedule_valid(r, benchmark_case.resources, benchmark_case.orders)


def test_c01_machine_overlap_detected(benchmark_case):
    """C01：把同设备第二个任务改成与第一个完全重叠，应检出设备重叠。"""
    _, tasks = _base(benchmark_case)
    by_machine: dict[str, list[int]] = {}
    for i, t in enumerate(tasks):
        if t.machine_id:
            by_machine.setdefault(t.machine_id, []).append(i)
    _, idxs = next((m, ids) for m, ids in by_machine.items() if len(ids) >= 2)
    t0, t1 = tasks[idxs[0]], tasks[idxs[1]]
    t1.start_time, t1.end_time = t0.start_time, t0.end_time
    v = validate_constraints(tasks, benchmark_case.orders, benchmark_case.resources)
    assert "C01" in _rule_ids(v)


def test_c02_route_sequence_detected(benchmark_case):
    """C02：把某订单中间工序号改成不连续值，应检出工艺路线顺序违约。"""
    _, tasks = _base(benchmark_case)
    by_order: dict[str, list[int]] = {}
    for i, t in enumerate(tasks):
        by_order.setdefault(t.order_id, []).append(i)
    idxs = next(ids for ids in by_order.values() if len(ids) >= 3)
    tasks[idxs[1]].sequence_no = 9
    v = validate_constraints(tasks, benchmark_case.orders, benchmark_case.resources)
    assert "C02" in _rule_ids(v)


def test_c03_release_time_detected(benchmark_case):
    """C03：把订单首道工序提前到 release_time 之前，应检出释放约束违约。"""
    _, tasks = _base(benchmark_case)
    first = next(t for t in tasks if t.sequence_no == 1)
    order = next(o for o in benchmark_case.orders if o.order_id == first.order_id)
    first.start_time = round(order.release_time - 10.0, 3)
    first.end_time = round(first.start_time + first.setup_time + first.processing_time, 4)
    v = validate_constraints(tasks, benchmark_case.orders, benchmark_case.resources)
    assert "C03" in _rule_ids(v)


def test_c04_process_capability_detected(benchmark_case):
    """C04：把任务派给不具备该工序能力的设备，应检出违约。"""
    _, tasks = _base(benchmark_case)
    bad = tasks[0]
    incapable = next(m for m in benchmark_case.resources.machines
                     if bad.process_id not in m.process_ids)
    bad.machine_id = incapable.machine_id
    v = validate_constraints(tasks, benchmark_case.orders, benchmark_case.resources)
    assert "C04" in _rule_ids(v)


def test_c05_material_shortage_detected(benchmark_case):
    """C05：把期初库存清零且取消全部补货，应检出物料透支。"""
    _, tasks = _base(benchmark_case)
    res = benchmark_case.resources.model_copy(deep=True)
    for material in res.materials:
        material.stock_quantity = 0.0
        material.replenishments = []
    v = validate_constraints(tasks, benchmark_case.orders, res)
    assert "C05" in _rule_ids(v)


def test_c06_worker_skill_detected(benchmark_case):
    """C06：给任务指派不存在/无资质的人员，应检出人员技能违约。"""
    _, tasks = _base(benchmark_case)
    tasks[0].worker_ids = ["W999"]
    v = validate_constraints(tasks, benchmark_case.orders, benchmark_case.resources)
    assert "C06" in _rule_ids(v)


def test_c07_completed_task_immutable_detected(benchmark_case):
    """C07：重调度后改动已完成任务的起止时间，应检出冻结任务被修改。"""
    _, tasks = _base(benchmark_case)
    old = tasks[0].model_copy(deep=True)
    tasks[0].start_time = round((old.start_time or 0.0) + 5.0, 3)
    tasks[0].end_time = round(tasks[0].start_time + tasks[0].setup_time + tasks[0].processing_time, 4)
    v = validate_constraints(
        tasks, benchmark_case.orders, benchmark_case.resources,
        locked_completed_ids={old.task_id}, previous_tasks_map={old.task_id: old},
    )
    assert "C07" in _rule_ids(v)


def test_c08_running_task_interrupted_detected(benchmark_case):
    """C08：非故障设备上的 RUNNING 任务被改派/改时间，应检出在制任务被非法中断。"""
    _, tasks = _base(benchmark_case)
    prev = tasks[0].model_copy(deep=True)
    prev.status = TaskStatus.RUNNING
    tasks[0].start_time = round((prev.start_time or 0.0) + 5.0, 3)
    tasks[0].end_time = round(tasks[0].start_time + tasks[0].setup_time + tasks[0].processing_time, 4)
    v = validate_constraints(
        tasks, benchmark_case.orders, benchmark_case.resources,
        in_progress_tasks={prev.task_id: prev}, failed_machines=set(), event_time=prev.start_time,
    )
    assert "C08" in _rule_ids(v)


def test_c08_failed_machine_remaining_time_detected(benchmark_case):
    """C08：故障设备中断任务若整段重做（未按剩余工时），应检出违约；按剩余工时可放行。"""
    _, tasks = _base(benchmark_case)
    prev = tasks[0].model_copy(deep=True)
    prev.status = TaskStatus.RUNNING
    prev.setup_time = 0.0
    prev.processing_time = 10.0
    prev.start_time = 100.0
    prev.end_time = 110.0
    # 事件时刻已加工 5 分钟，剩余应为 5；新任务仍排 10 分钟 -> 违约
    tasks[0].processing_time = 10.0
    tasks[0].start_time = 100.0
    tasks[0].end_time = 110.0
    failed = {prev.machine_id}
    v = validate_constraints(
        tasks, benchmark_case.orders, benchmark_case.resources,
        in_progress_tasks={prev.task_id: prev}, failed_machines=failed, event_time=105.0,
    )
    assert "C08" in _rule_ids(v)

    # 只重排剩余 5 分钟 -> 不应再报 C08
    tasks[0].processing_time = 5.0
    tasks[0].end_time = 105.0
    v_ok = validate_constraints(
        tasks, benchmark_case.orders, benchmark_case.resources,
        in_progress_tasks={prev.task_id: prev}, failed_machines=failed, event_time=105.0,
    )
    assert "C08" not in _rule_ids(v_ok)


def test_c09_fault_window_detected(benchmark_case):
    """C09：给任务所在设备写入覆盖其加工窗的故障窗，应检出禁排违约。"""
    _, tasks = _base(benchmark_case)
    res = benchmark_case.resources.model_copy(deep=True)
    target = tasks[0]
    machine = next(m for m in res.machines if m.machine_id == target.machine_id)
    machine.unavailable_windows.append(
        TimeWindowSchema(start_time=target.start_time, end_time=target.end_time, reason="TEST")
    )
    v = validate_constraints(tasks, benchmark_case.orders, res)
    assert "C09" in _rule_ids(v)


def test_c10_invalid_duration_detected(benchmark_case):
    """C10：负工时或 end != start + setup + processing 都应检出时长非法。"""
    _, tasks = _base(benchmark_case)
    tasks[0].processing_time = -1.0
    v = validate_constraints(tasks, benchmark_case.orders, benchmark_case.resources)
    assert "C10" in _rule_ids(v)

    _, tasks = _base(benchmark_case)
    t = tasks[0]
    t.end_time = round(t.start_time + t.setup_time + t.processing_time + 5.0, 4)
    v2 = validate_constraints(tasks, benchmark_case.orders, benchmark_case.resources)
    assert "C10" in _rule_ids(v2)


def test_assert_raises_on_violation(benchmark_case):
    """assert_schedule_valid：存在违约时必须抛 AssertionError。"""
    r = run_fifo(benchmark_case.orders, benchmark_case.resources)
    tasks = [t.model_copy(deep=True) for t in r.tasks]
    tasks[0].processing_time = -1.0
    bad = r.model_copy(update={"tasks": tasks})
    with pytest.raises(AssertionError):
        assert_schedule_valid(bad, benchmark_case.resources, benchmark_case.orders)


def test_validate_schedule_entry(benchmark_case):
    """独立入口 validate_schedule：对合法方案返回空违约列表。"""
    r = run_fifo(benchmark_case.orders, benchmark_case.resources)
    assert validate_schedule(r, benchmark_case.resources, benchmark_case.orders) == []
