"""OrderService 业务逻辑单元测试。"""

from __future__ import annotations

import sys
from pathlib import Path
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from app.core.constants import OrderStatus
from app.core.exceptions import BusinessValidationError, NotFoundError
from app.schemas import BenchmarkCaseSchema, OrderCreateSchema
from app.services import OrderService
from init_database import seed_benchmark_data


def test_order_service_create_and_validate_product(
    db_session,
    benchmark_case: BenchmarkCaseSchema,
) -> None:
    seed_benchmark_data(db_session, benchmark_case)

    orders = OrderService.list_orders(db_session)
    assert len(orders) == 15

    created = OrderService.create_order(
        db_session,
        OrderCreateSchema(
            product_type="C",
            quantity=12,
            priority=3,
            release_time=10.0,
            due_time=180.0,
        ),
    )
    assert created.order_id == "O016"
    assert OrderService.get_order(db_session, "O016").product_type == "C"

    with pytest.raises(BusinessValidationError):
        OrderService.create_order(
            db_session,
            OrderCreateSchema(
                product_type="UNKNOWN_Z",
                quantity=5,
                priority=1,
                release_time=0.0,
                due_time=100.0,
            ),
        )


def test_order_service_status_and_delete_guards(
    db_session,
    benchmark_case: BenchmarkCaseSchema,
) -> None:
    seed_benchmark_data(db_session, benchmark_case)

    with pytest.raises(NotFoundError):
        OrderService.get_order(db_session, "O999")

    with pytest.raises(NotFoundError):
        OrderService.update_order_status(db_session, "O999", OrderStatus.CANCELLED)

    with pytest.raises(NotFoundError):
        OrderService.delete_order(db_session, "O999")

    # 已完成订单禁止回退为 PENDING
    OrderService.update_order_status(db_session, "O001", OrderStatus.COMPLETED)
    with pytest.raises(BusinessValidationError):
        OrderService.update_order_status(db_session, "O001", OrderStatus.PENDING)

    # 加工中订单禁止删除
    OrderService.update_order_status(db_session, "O002", OrderStatus.PROCESSING)
    with pytest.raises(BusinessValidationError):
        OrderService.delete_order(db_session, "O002")

    # 待排产订单允许删除
    OrderService.delete_order(db_session, "O003")
    with pytest.raises(NotFoundError):
        OrderService.get_order(db_session, "O003")


def test_order_service_machines_and_snapshot(
    db_session,
    benchmark_case: BenchmarkCaseSchema,
) -> None:
    seed_benchmark_data(db_session, benchmark_case)

    machines = OrderService.list_machines(db_session)
    assert len(machines) == 8

    snapshot = OrderService.get_resource_snapshot(db_session, current_time=25.0)
    assert snapshot.current_time == 25.0
    assert len(snapshot.machines) == 8
    assert len(snapshot.process_routes) == 12
