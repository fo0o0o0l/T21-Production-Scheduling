"""Day 1-2 核心公共契约、ORM 建表与基准算例验收测试。"""

from __future__ import annotations

import sys
from pathlib import Path
import pytest
from pydantic import ValidationError
from sqlalchemy import inspect

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from app.core.constants import (
    AGENT_MATERIAL_ID,
    AGENT_SCHEDULER_ID,
    EventType,
    MachineStatus,
    MessageType,
    OrderStatus,
    TaskStatus,
    make_device_agent_id,
    make_order_agent_id,
)
from app.schemas import (
    AgentMessageSchema,
    BenchmarkCaseSchema,
    MachineFailurePayloadSchema,
    ObjectiveValuesSchema,
    OrderSchema,
    RescheduleComparisonSchema,
    ScheduleResultSchema,
    TaskSchema,
    TimeWindowSchema,
)
from generate_data import generate_benchmark_case
from init_database import seed_benchmark_data


def test_enums_and_agent_id_helpers() -> None:
    assert TaskStatus.SCHEDULED.value == "SCHEDULED"
    assert MachineStatus.DOWN.value == "DOWN"
    assert OrderStatus.PROCESSING.value == "PROCESSING"
    assert EventType.MACHINE_FAILURE.value == "MACHINE_FAILURE"
    assert MessageType.CFP.value == "CFP"
    assert AGENT_SCHEDULER_ID == "AGENT_SCHEDULER"
    assert AGENT_MATERIAL_ID == "AGENT_MATERIAL"
    assert make_device_agent_id("M001") == "AGENT_DEVICE_M001"
    assert make_order_agent_id("O001") == "AGENT_ORDER_O001"


def test_schema_validation_guards() -> None:
    with pytest.raises(ValidationError):
        TimeWindowSchema(start_time=50.0, end_time=30.0)

    with pytest.raises(ValidationError):
        OrderSchema(
            order_id="O999",
            product_type="A",
            quantity=5,
            release_time=100.0,
            due_time=80.0,
        )

    with pytest.raises(ValidationError):
        MachineFailurePayloadSchema(machine_id="M001", down_start=40.0, down_end=40.0)


def test_reschedule_and_agent_message_roundtrip(benchmark_case: BenchmarkCaseSchema) -> None:
    msg = AgentMessageSchema(
        message_id="MSG0001",
        sender=AGENT_SCHEDULER_ID,
        receiver=make_device_agent_id("M001"),
        message_type=MessageType.CFP,
        task_id="T001",
        payload={"process_id": "P001"},
        simulation_time=10.0,
    )
    assert AgentMessageSchema.model_validate_json(msg.model_dump_json()) == msg

    metrics = ObjectiveValuesSchema(
        on_time_delivery_rate=86.7,
        machine_utilization=81.5,
        changeover_count=4,
        total_setup_time=52.0,
        makespan=310.0,
    )
    schedule = ScheduleResultSchema(
        schedule_id="SCH001",
        algorithm="GA_CONTRACT_NET",
        feasible=True,
        assert_passed=True,
        objective_values=metrics,
        tasks=[
            TaskSchema(
                task_id="T001",
                order_id="O001",
                product_type="A",
                process_id="P001",
                sequence_no=1,
                machine_id="M001",
                worker_ids=["W001"],
                setup_time=0.0,
                processing_time=20.0,
                start_time=0.0,
                end_time=20.0,
                status=TaskStatus.SCHEDULED,
            )
        ],
        runtime_seconds=1.25,
    )
    diff = RescheduleComparisonSchema(
        event=benchmark_case.sample_events[0],
        before_schedule_id="SCH000",
        after_schedule=schedule,
        before_metrics=metrics,
        after_metrics=metrics,
        delta_metrics={"on_time_diff": 0.0},
        affected_task_ids=["T001"],
        reschedule_seconds=1.25,
    )
    assert diff.reschedule_seconds <= 5.0
    assert diff.after_schedule.assert_passed is True


def test_benchmark_case_reproducible_and_complete(benchmark_case: BenchmarkCaseSchema) -> None:
    case_a = generate_benchmark_case(seed=42)
    case_b = generate_benchmark_case(seed=42)
    assert case_a.model_dump() == case_b.model_dump()

    assert len(benchmark_case.resources.machines) >= 8
    process_ids = {s.process_id for s in benchmark_case.resources.process_routes}
    assert len(process_ids) >= 3
    assert len(benchmark_case.resources.changeover_rules) == 16
    assert len(benchmark_case.resources.materials) >= 3
    assert len(benchmark_case.resources.workers) >= 6
    assert len(benchmark_case.orders) >= 12
    assert {e.event_type for e in benchmark_case.sample_events} == {
        EventType.NEW_ORDER,
        EventType.MACHINE_FAILURE,
        EventType.MATERIAL_SHORTAGE,
    }


def test_sqlite_15_tables_and_seed(db_session, benchmark_case: BenchmarkCaseSchema) -> None:
    tables = set(inspect(db_session.bind).get_table_names())
    expected_tables = {
        "orders",
        "machines",
        "machine_processes",
        "processes",
        "product_routes",
        "changeover_rules",
        "materials",
        "material_arrivals",
        "workers",
        "production_tasks",
        "schedule_plans",
        "schedule_details",
        "agent_messages",
        "simulation_events",
        "experiment_results",
    }
    assert expected_tables.issubset(tables)

    seed_benchmark_data(db_session, benchmark_case)
    # 再次执行应保持幂等，不重复报错
    seed_benchmark_data(db_session, benchmark_case)

    from app.models import MachineModel, OrderModel, WorkerModel

    assert db_session.query(MachineModel).count() == len(benchmark_case.resources.machines)
    assert db_session.query(OrderModel).count() == len(benchmark_case.orders)
    assert db_session.query(WorkerModel).count() == len(benchmark_case.resources.workers)
