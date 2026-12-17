"""业务编排服务层（Simulation / Scheduling / Event / Experiment Service）独立集成测试。

【测试目标】
验证即使脱离 FastAPI HTTP 路由与 WebSocket 传输层，直接调用 `app.services` 暴露的五个编排服务，
也能完整完成“状态总览 -> 智能排程 -> 仿真推进 -> 扰动重调度 -> 批量实验 -> 恢复初始数据”闭环。
"""

from __future__ import annotations

import pytest
from app.core.constants import AlgorithmType, EventType
from app.core.exceptions import NotFoundError
from app.schemas import BenchmarkCaseSchema
from app.services import (
    EventService,
    ExperimentService,
    SchedulingService,
    SimulationService,
    runtime_bridge,
)
from init_database import seed_benchmark_data


def test_services_layer_end_to_end_without_http(db_session, benchmark_case: BenchmarkCaseSchema) -> None:
    """校验四个新增 Service 与 RuntimeBridge 独立脱离 API 层直接调用全闭环通过。"""
    seed_benchmark_data(db_session, benchmark_case)
    runtime_bridge._schedule_seq = 0
    runtime_bridge._event_seq = 0
    runtime_bridge._msg_seq = 0
    runtime_bridge.reset(db_session)

    # 1. SimulationService 初始概览与启动/步进/暂停
    overview = SimulationService.get_overview(db_session)
    assert overview["data_mode"] == "real_simulation"
    assert len(overview["state"]["orders"]) == 15

    # 2. SchedulingService 生成方案 + 查询详情 + 查询不存在报 NotFoundError
    schedule = SchedulingService.run_schedule(db_session, algorithm=AlgorithmType.GA_CONTRACT_NET, seed=42)
    assert schedule.assert_passed is True
    assert SchedulingService.get_latest_schedule(db_session) is not None
    detail = SchedulingService.get_schedule_detail(db_session, schedule.schedule_id)
    assert detail.schedule_id == schedule.schedule_id
    pareto = SchedulingService.get_pareto_front(db_session, schedule.schedule_id)
    assert len(pareto) >= 1
    with pytest.raises(NotFoundError):
        SchedulingService.get_schedule_detail(db_session, "SCH-NOT-EXIST")

    # 3. 推进仿真并用 EventService 注入故障重调度
    stepped = SimulationService.step(db_session, delta_minutes=20.0)
    assert stepped.simulation_time == 20.0
    comp = EventService.inject_event_and_reschedule(
        db_session,
        event_type=EventType.MACHINE_FAILURE,
        event_time=25.0,
        payload={"machine_id": "M002", "down_start": 25.0, "down_end": 70.0, "reason": "service_test"},
    )
    assert comp.after_schedule.assert_passed is True
    assert comp.reschedule_seconds < 5.0
    assert len(EventService.list_events(db_session)) == 1

    # 4. ExperimentService 执行对照实验与按算法过滤
    records = ExperimentService.run_experiments(db_session, experiment_ids=["EXP001"], seed=42)
    assert len(records) == 2
    assert len(ExperimentService.list_results(db_session, algorithm=AlgorithmType.GA_CONTRACT_NET)) == 1

    # 5. SimulationService 出厂基准重置清理全部历史
    clean_state = SimulationService.factory_reset(db_session)
    assert clean_state.simulation_time == 0.0
    assert clean_state.tasks == []
    assert EventService.list_events(db_session) == []
    assert ExperimentService.list_results(db_session) == []
