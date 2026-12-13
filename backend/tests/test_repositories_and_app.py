"""仓储层与 FastAPI 主入口集成验收测试。"""

from __future__ import annotations

import sys
from pathlib import Path
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from app.core.constants import (
    AGENT_SCHEDULER_ID,
    AlgorithmType,
    EventStatus,
    EventType,
    MachineStatus,
    MessageType,
    OrderStatus,
    TaskStatus,
    make_device_agent_id,
)
from app.core.exceptions import ConflictError
from app.database.repositories import (
    AgentEventRepository,
    ExperimentRepository,
    OrderRepository,
    ResourceRepository,
    ScheduleRepository,
)
from app.database.session import get_db
from app.main import create_app
from app.models import Base
from app.schemas import (
    AgentMessageSchema,
    BenchmarkCaseSchema,
    ExperimentRecordSchema,
    MaterialArrivalSchema,
    ObjectiveValuesSchema,
    OrderCreateSchema,
    OrderSchema,
    ParetoPointSchema,
    ScheduleResultSchema,
    TaskSchema,
    TimeWindowSchema,
)
from init_database import seed_benchmark_data


def test_order_repository_crud_and_conflict(db_session, benchmark_case: BenchmarkCaseSchema) -> None:
    seed_benchmark_data(db_session, benchmark_case)

    all_orders = OrderRepository.list_all(db_session)
    assert len(all_orders) == 15
    assert OrderRepository.next_order_id(db_session) == "O016"

    created = OrderRepository.create(
        db_session,
        OrderCreateSchema(product_type="B", quantity=8, priority=3, release_time=50.0, due_time=180.0),
    )
    assert created.order_id == "O016"
    assert created.status == OrderStatus.PENDING

    with pytest.raises(ConflictError):
        OrderRepository.create(
            db_session,
            OrderSchema(
                order_id="O016",
                product_type="A",
                quantity=5,
                priority=1,
                release_time=0.0,
                due_time=100.0,
            ),
        )

    updated = OrderRepository.update_status(db_session, "O016", OrderStatus.SCHEDULED)
    assert updated is not None and updated.status == OrderStatus.SCHEDULED
    assert len(OrderRepository.list_all(db_session, status=OrderStatus.SCHEDULED)) == 1

    assert OrderRepository.delete(db_session, "O016") is True
    assert OrderRepository.get_by_id(db_session, "O016") is None


def test_resource_repository_snapshot_and_updates(db_session, benchmark_case: BenchmarkCaseSchema) -> None:
    seed_benchmark_data(db_session, benchmark_case)

    snapshot = ResourceRepository.load_resource_snapshot(db_session, current_time=15.0)
    assert snapshot.current_time == 15.0
    assert len(snapshot.machines) == 8
    assert len(snapshot.process_routes) == 12
    assert len(snapshot.changeover_rules) == 16
    assert len(snapshot.materials) == 3
    assert sum(len(m.replenishments) for m in snapshot.materials) == 6
    assert len(snapshot.workers) == 6

    updated_machine = ResourceRepository.update_machine_state(
        db_session,
        "M002",
        status=MachineStatus.DOWN,
        available_time=150.0,
        current_product_type="B",
        current_task_id=None,
        unavailable_windows=[TimeWindowSchema(start_time=90.0, end_time=150.0, reason="spindle")],
    )
    assert updated_machine is not None
    assert updated_machine.status == MachineStatus.DOWN
    assert updated_machine.current_product_type == "B"
    assert updated_machine.current_task_id is None
    assert len(updated_machine.unavailable_windows) == 1

    updated_mat = ResourceRepository.update_material_stock(db_session, "MAT001", 70.0)
    assert updated_mat is not None and updated_mat.stock_quantity == 70.0
    updated_mat2 = ResourceRepository.add_material_arrival(
        db_session,
        "MAT001",
        MaterialArrivalSchema(arrival_time=200.0, quantity=50.0),
    )
    assert updated_mat2 is not None and len(updated_mat2.replenishments) == 3


def test_schedule_repository_save_and_pareto(db_session, benchmark_case: BenchmarkCaseSchema) -> None:
    seed_benchmark_data(db_session, benchmark_case)

    metrics = ObjectiveValuesSchema(
        on_time_delivery_rate=93.3,
        machine_utilization=84.2,
        changeover_count=3,
        total_setup_time=36.0,
        makespan=285.0,
        weighted_score=0.91,
    )
    task = TaskSchema(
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
    pareto_point = ParetoPointSchema(point_id="PT01", objectives=metrics, tasks=[task])
    schedule = ScheduleResultSchema(
        schedule_id="SCH001",
        algorithm=AlgorithmType.GA_CONTRACT_NET,
        feasible=True,
        assert_passed=True,
        objective_values=metrics,
        tasks=[task],
        pareto_front=[pareto_point],
        violations=[],
        runtime_seconds=1.18,
    )

    saved = ScheduleRepository.save_schedule(db_session, schedule)
    assert saved.schedule_id == "SCH001"
    assert len(saved.tasks) == 1
    assert saved.tasks[0].worker_ids == ["W001"]
    assert len(saved.pareto_front) == 1

    pareto = ScheduleRepository.get_pareto_front(db_session, "SCH001")
    assert pareto is not None and len(pareto) == 1
    assert len(ScheduleRepository.list_schedules(db_session)) == 1
    assert len(ScheduleRepository.list_tasks(db_session, order_id="O001")) == 1


def test_agent_event_and_experiment_repositories(
    db_session,
    benchmark_case: BenchmarkCaseSchema,
) -> None:
    msgs = [
        AgentMessageSchema(
            message_id="MSG0001",
            sender=AGENT_SCHEDULER_ID,
            receiver=make_device_agent_id("M001"),
            message_type=MessageType.CFP,
            task_id="T001",
            payload={"process_id": "P001"},
            simulation_time=0.0,
        ),
        AgentMessageSchema(
            message_id="MSG0002",
            sender=make_device_agent_id("M001"),
            receiver=AGENT_SCHEDULER_ID,
            message_type=MessageType.PROPOSE,
            task_id="T001",
            payload={"bid_score": 0.92},
            simulation_time=0.0,
        ),
    ]
    assert AgentEventRepository.save_messages_bulk(db_session, msgs) == 2
    assert len(AgentEventRepository.list_messages(db_session, message_type=MessageType.PROPOSE)) == 1

    evt = AgentEventRepository.save_event(db_session, benchmark_case.sample_events[1], reschedule_seconds=0.0)
    assert evt.event_type == EventType.MACHINE_FAILURE
    updated_evt = AgentEventRepository.update_event_result(
        db_session,
        evt.event_id,
        EventStatus.PROCESSED,
        reschedule_seconds=1.42,
    )
    assert updated_evt is not None and updated_evt.status == EventStatus.PROCESSED
    assert len(AgentEventRepository.list_events(db_session, event_type=EventType.MACHINE_FAILURE)) == 1

    records = [
        ExperimentRecordSchema(
            experiment_id="EXP001",
            scenario="baseline",
            algorithm=AlgorithmType.FIFO,
            seed=42,
            order_count=15,
            on_time_rate=66.7,
            machine_utilization=71.0,
            changeover_count=9,
            total_setup_time=130.0,
            makespan=340.0,
        ),
        ExperimentRecordSchema(
            experiment_id="EXP001",
            scenario="baseline",
            algorithm=AlgorithmType.GA_CONTRACT_NET,
            seed=42,
            order_count=15,
            on_time_rate=86.7,
            on_time_rel_vs_fifo=29.99,
            on_time_pp_vs_fifo=20.0,
            machine_utilization=82.5,
            util_rel_vs_fifo=16.2,
            changeover_count=4,
            total_setup_time=54.0,
            makespan=285.0,
            reschedule_seconds=1.35,
        ),
    ]
    assert ExperimentRepository.save_records_bulk(db_session, records) == 2
    assert len(ExperimentRepository.list_records(db_session, scenario="baseline")) == 2
    assert len(ExperimentRepository.list_records(db_session, algorithm=AlgorithmType.GA_CONTRACT_NET)) == 1
    assert ExperimentRepository.clear_all(db_session) == 2


def test_fastapi_app_health_and_error_handling() -> None:
    # FastAPI sync 路由运行在 AnyIO 工作线程中，内存 SQLite 需使用 StaticPool 跨线程共享同一连接
    mem_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=mem_engine)
    TestingSession = sessionmaker(bind=mem_engine, autocommit=False, autoflush=False)

    def _override_get_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db

    @app.get("/api/v1/_test_conflict")
    def _raise_conflict() -> None:
        raise ConflictError("模拟冲突错误")

    try:
        with TestClient(app) as client:
            root_resp = client.get("/")
            assert root_resp.status_code == 200
            assert root_resp.json()["code"] == 0

            health_resp = client.get("/api/v1/health")
            assert health_resp.status_code == 200
            health_body = health_resp.json()
            assert health_body["code"] == 0
            assert health_body["data"]["status"] == "ok"
            assert health_body["data"]["table_count"] == 15

            not_found_resp = client.get("/api/v1/nonexistent")
            assert not_found_resp.status_code == 404
            assert not_found_resp.json()["code"] == 4040
            assert "Traceback" not in not_found_resp.text

            conflict_resp = client.get("/api/v1/_test_conflict")
            assert conflict_resp.status_code == 409
            assert conflict_resp.json() == {"code": 4090, "message": "模拟冲突错误", "data": None}
    finally:
        mem_engine.dispose()
