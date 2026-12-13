# -*- coding: utf-8 -*-
"""成员 D —— C01~C10 硬约束校验与自动断言单元测试（规范 §7.3 / §3.1）。

覆盖：合法方案 0 违约、设备重叠 C01、工艺能力 C04、故障窗 C09、时长 C10、
assert_schedule_valid 断言抛出、以及独立复检入口 validate_schedule。

运行：cd backend && pytest tests/test_constraints.py -q
"""

from __future__ import annotations

import pytest

from app.algorithms import assert_schedule_valid, optimize, validate_schedule
from app.algorithms.constraints import validate_constraints
from app.schemas import TaskSchema, TimeWindowSchema


def test_valid_schedule_zero_violations(benchmark_case):
    """合法方案：十项约束全过、违约清单为空。"""
    r = optimize(benchmark_case.orders, benchmark_case.resources)
    v = validate_constraints(r.tasks, benchmark_case.orders, benchmark_case.resources)
    assert v == []
    assert_schedule_valid(r, benchmark_case.resources, benchmark_case.orders)


def test_c01_machine_overlap_detected(benchmark_case):
    """C01：把某任务改到与同设备另一任务重叠的时段，应检出设备重叠违约。"""
    r = optimize(benchmark_case.orders, benchmark_case.resources)
    tasks = [t.model_copy(deep=True) for t in r.tasks]
    # 找同一台设备上的两个任务，令第二个与第一个时间重叠
    by_machine: dict[str, list[int]] = {}
    for i, t in enumerate(tasks):
        if t.machine_id:
            by_machine.setdefault(t.machine_id, []).append(i)
    mid, idxs = next((m, ids) for m, ids in by_machine.items() if len(ids) >= 2)
    t0, t1 = tasks[idxs[0]], tasks[idxs[1]]
    t1.start_time = t0.start_time
    t1.end_time = t0.end_time
    v = validate_constraints(tasks, benchmark_case.orders, benchmark_case.resources)
    assert any(x.rule_id == "C01" for x in v)


def test_c04_process_capability_detected(benchmark_case):
    """C04：把任务派给不具备该工序能力的设备，应检出违约。"""
    r = optimize(benchmark_case.orders, benchmark_case.resources)
    tasks = [t.model_copy(deep=True) for t in r.tasks]
    bad = tasks[0]
    incapable = next(m for m in benchmark_case.resources.machines
                     if bad.process_id not in m.process_ids)
    bad.machine_id = incapable.machine_id
    v = validate_constraints(tasks, benchmark_case.orders, benchmark_case.resources)
    assert any(x.rule_id == "C04" for x in v)


def test_c09_fault_window_detected(benchmark_case):
    """C09：给任务所在设备写入覆盖其加工窗的故障窗，应检出禁排违约。"""
    r = optimize(benchmark_case.orders, benchmark_case.resources)
    res = benchmark_case.resources.model_copy(deep=True)
    target = r.tasks[0]
    machine = next(m for m in res.machines if m.machine_id == target.machine_id)
    machine.unavailable_windows.append(
        TimeWindowSchema(start_time=target.start_time, end_time=target.end_time, reason="TEST")
    )
    v = validate_constraints(r.tasks, benchmark_case.orders, res)
    assert any(x.rule_id == "C09" for x in v)


def test_c10_invalid_duration_detected(benchmark_case):
    """C10：把任务工时改为负数，应检出时长非法违约。"""
    r = optimize(benchmark_case.orders, benchmark_case.resources)
    tasks = [t.model_copy(deep=True) for t in r.tasks]
    tasks[0].processing_time = -1.0
    v = validate_constraints(tasks, benchmark_case.orders, benchmark_case.resources)
    assert any(x.rule_id == "C10" for x in v)


def test_assert_raises_on_violation(benchmark_case):
    """assert_schedule_valid：存在违约时必须抛 AssertionError。"""
    r = optimize(benchmark_case.orders, benchmark_case.resources)
    tasks = [t.model_copy(deep=True) for t in r.tasks]
    tasks[0].processing_time = -1.0
    bad = r.model_copy(update={"tasks": tasks})
    with pytest.raises(AssertionError):
        assert_schedule_valid(bad, benchmark_case.resources, benchmark_case.orders)


def test_validate_schedule_entry(benchmark_case):
    """独立入口 validate_schedule：对合法方案返回空违约列表。"""
    r = optimize(benchmark_case.orders, benchmark_case.resources)
    assert validate_schedule(r, benchmark_case.resources, benchmark_case.orders) == []
