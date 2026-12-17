"""成员 E 核心 FastAPI 路由、实时重调度与 WebSocket 集成测试。

调用方：pytest 测试套件（tests/test_api.py）。
"""

from __future__ import annotations

import sys
from pathlib import Path
import zipfile
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import app.api.simulation as simulation_api
from app.api._runtime_bridge import runtime_bridge
from app.database.session import get_db
from app.main import create_app
from app.models import Base
from app.schemas import BenchmarkCaseSchema
from init_database import seed_benchmark_data


@pytest.fixture()
def api_client(benchmark_case: BenchmarkCaseSchema, monkeypatch: pytest.MonkeyPatch):
    """构造挂载真实基准数据与内存 SQLite 的隔离 FastAPI TestClient。"""
    mem_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=mem_engine)
    TestingSession = sessionmaker(bind=mem_engine, autocommit=False, autoflush=False)

    with TestingSession() as seed_db:
        seed_benchmark_data(seed_db, benchmark_case)
        runtime_bridge._schedule_seq = 0
        runtime_bridge._event_seq = 0
        runtime_bridge._msg_seq = 0
        runtime_bridge.reset(seed_db)

    def _override_get_db():
        session = TestingSession()
        try:
            yield session
        finally:
            session.close()

    monkeypatch.setattr(simulation_api, "SessionLocal", TestingSession)
    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db

    try:
        with TestClient(app) as client:
            yield client
    finally:
        mem_engine.dispose()


def test_health_endpoint_contract(api_client: TestClient) -> None:
    """校验独立 app/api/health.py 路由：返回结构、数据库方言与表数量与内联实现保持一致。"""
    health_resp = api_client.get("/api/v1/health")
    assert health_resp.status_code == 200
    body = health_resp.json()
    assert body["code"] == 0
    assert body["message"] == "success"
    assert body["data"]["status"] == "ok"
    assert body["data"]["database_dialect"] == "sqlite"
    assert body["data"]["table_count"] == 15

    mounted = set(api_client.get("/").json()["data"]["mounted_routers"])
    assert "health" in mounted


def test_simulation_lifecycle_and_overview(api_client: TestClient) -> None:
    state_resp = api_client.get("/api/v1/simulation/state")
    assert state_resp.status_code == 200
    assert state_resp.json()["data"]["simulation_time"] == 0.0
    assert len(state_resp.json()["data"]["machines"]) == 8

    overview_resp = api_client.get("/api/v1/simulation/overview")
    assert overview_resp.status_code == 200
    overview = overview_resp.json()["data"]
    assert overview["data_mode"] == "real_simulation"
    assert len(overview["agent_statuses"]) >= 10

    start_resp = api_client.post("/api/v1/simulation/start", json={"seed": 42, "step_minutes": 10.0})
    assert start_resp.status_code == 200
    assert start_resp.json()["data"]["simulation_time"] == 10.0

    step_resp = api_client.post("/api/v1/simulation/step", json={"delta_minutes": 15.0})
    assert step_resp.status_code == 200
    assert step_resp.json()["data"]["simulation_time"] == 25.0

    stop_resp = api_client.post("/api/v1/simulation/stop")
    assert stop_resp.status_code == 200

    reset_resp = api_client.post("/api/v1/simulation/reset")
    assert reset_resp.status_code == 200
    assert reset_resp.json()["data"]["simulation_time"] == 0.0


def test_scheduling_fifo_ga_and_pareto(api_client: TestClient) -> None:
    fifo_resp = api_client.post("/api/v1/scheduling/run", json={"algorithm": "FIFO", "seed": 42})
    assert fifo_resp.status_code == 200
    fifo_data = fifo_resp.json()["data"]
    assert fifo_data["assert_passed"] is True
    assert fifo_data["violations"] == []

    ga_resp = api_client.post("/api/v1/scheduling/run", json={"algorithm": "GA_CONTRACT_NET", "seed": 42})
    assert ga_resp.status_code == 200
    ga_data = ga_resp.json()["data"]
    assert ga_data["assert_passed"] is True
    assert len(ga_data["tasks"]) == 45
    assert len(ga_data["pareto_front"]) >= 1

    # 智能优化在基准算例上应保持更高或更优目标
    assert ga_data["objective_values"]["on_time_delivery_rate"] >= fifo_data["objective_values"]["on_time_delivery_rate"]

    sid = ga_data["schedule_id"]
    detail_resp = api_client.get(f"/api/v1/scheduling/{sid}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["data"]["schedule_id"] == sid

    pareto_resp = api_client.get(f"/api/v1/scheduling/{sid}/pareto")
    assert pareto_resp.status_code == 200
    assert len(pareto_resp.json()["data"]) >= 1


def test_events_inject_three_disturbances_under_5s(api_client: TestClient) -> None:
    api_client.post("/api/v1/scheduling/run", json={"algorithm": "GA_CONTRACT_NET", "seed": 42})

    # 1. 插单扰动
    r1 = api_client.post(
        "/api/v1/events/inject",
        json={
            "event_type": "NEW_ORDER",
            "event_time": 40.0,
            "payload": {
                "order": {
                    "order_id": "O016",
                    "product_type": "B",
                    "quantity": 10,
                    "priority": 3,
                    "release_time": 40.0,
                    "due_time": 175.0,
                }
            },
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()["data"]
    assert d1["reschedule_seconds"] <= 5.0
    assert d1["after_schedule"]["assert_passed"] is True
    assert "on_time_diff" in d1["delta_metrics"]

    # 2. 设备故障扰动
    r2 = api_client.post(
        "/api/v1/events/inject",
        json={
            "event_type": "MACHINE_FAILURE",
            "event_time": 75.0,
            "payload": {"machine_id": "M002", "down_start": 75.0, "down_end": 135.0, "reason": "fault"},
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()["data"]
    assert d2["reschedule_seconds"] <= 5.0
    assert d2["after_schedule"]["assert_passed"] is True

    # 3. 物料短缺扰动
    r3 = api_client.post(
        "/api/v1/events/inject",
        json={
            "event_type": "MATERIAL_SHORTAGE",
            "event_time": 95.0,
            "payload": {"material_id": "MAT001", "shortage_qty": 20.0, "restock_time": 140.0, "restock_qty": 35.0},
        },
    )
    assert r3.status_code == 200
    d3 = r3.json()["data"]
    assert d3["reschedule_seconds"] <= 5.0
    assert d3["after_schedule"]["assert_passed"] is True

    list_resp = api_client.get("/api/v1/events")
    assert list_resp.status_code == 200
    assert len(list_resp.json()["data"]) == 3


def test_experiments_run_and_filter(api_client: TestClient) -> None:
    run_resp = api_client.post("/api/v1/experiments/run", json={"experiment_ids": ["EXP001", "EXP003"], "seed": 42})
    assert run_resp.status_code == 200
    records = run_resp.json()["data"]
    assert len(records) == 4
    assert all(r["assert_passed"] is True for r in records)

    res_resp = api_client.get("/api/v1/experiments/results", params={"algorithm": "GA_CONTRACT_NET"})
    assert res_resp.status_code == 200
    assert len(res_resp.json()["data"]) == 2

    # 再次跑批只选 EXP001 时应覆盖清理前次结果，不保留历史残留
    rerun_resp = api_client.post("/api/v1/experiments/run", json={"experiment_ids": ["EXP001"], "seed": 42})
    assert rerun_resp.status_code == 200
    all_after_rerun = api_client.get("/api/v1/experiments/results").json()["data"]
    assert len(all_after_rerun) == 2


def test_websocket_simulation_stream(api_client: TestClient) -> None:
    with api_client.websocket_connect("/ws/simulation") as ws:
        frame = ws.receive_json()
        assert frame["type"] == "state_update"
        assert len(frame["data"]["machines"]) == 8

        ws.send_text("ping")
        pong = ws.receive_json()
        assert pong["type"] == "pong"


def test_member_c_routes_and_all_routers_mounted(api_client: TestClient) -> None:
    """端到端校验 7 组已挂载路由及成员 C 订单/设备/多智能体协同接口。"""
    root_resp = api_client.get("/")
    assert root_resp.status_code == 200
    mounted = set(root_resp.json()["data"]["mounted_routers"])
    assert {"agents", "events", "experiments", "health", "machines", "orders", "scheduling", "simulation"}.issubset(mounted)

    orders_resp = api_client.get("/api/v1/orders")
    assert orders_resp.status_code == 200
    orders = orders_resp.json()["data"]
    assert len(orders) == 15

    detail_resp = api_client.get(f"/api/v1/orders/{orders[0]['order_id']}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["data"]["order_id"] == orders[0]["order_id"]

    machines_resp = api_client.get("/api/v1/machines")
    assert machines_resp.status_code == 200
    assert len(machines_resp.json()["data"]) == 8

    snap_resp = api_client.get("/api/v1/machines/snapshot")
    assert snap_resp.status_code == 200
    assert len(snap_resp.json()["data"]["process_routes"]) == 12

    ctx_resp = api_client.get("/api/v1/agents/context")
    assert ctx_resp.status_code == 200
    assert len(ctx_resp.json()["data"]["agents"]) >= 10

    run_resp = api_client.post("/api/v1/scheduling/run", json={"algorithm": "GA_CONTRACT_NET", "seed": 42})
    assert run_resp.status_code == 200

    msg_resp = api_client.get("/api/v1/agents/messages", params={"limit": 1000})
    assert msg_resp.status_code == 200
    messages = msg_resp.json()["data"]
    msg_types = {m["message_type"] for m in messages}
    assert {"CFP", "PROPOSE", "ACCEPT", "INFORM"}.issubset(msg_types)


def test_order_sync_agent_live_status_and_clean_reset(api_client: TestClient) -> None:
    """回归验证：新建订单同步仿真、Agent 展示真实时钟与订单规模、重置彻底清理故障窗。"""
    # 1. 新建订单后，simulation/state 应立即同步可见
    create_resp = api_client.post(
        "/api/v1/orders",
        json={"product_type": "A", "quantity": 8, "priority": 2, "release_time": 0.0, "due_time": 180.0},
    )
    assert create_resp.status_code == 200
    state_after_create = api_client.get("/api/v1/simulation/state").json()["data"]
    assert len(state_after_create["orders"]) == 16

    # 2. 推进仿真并验证 AGENT_SCHEDULER 真实反映订单数与活跃时钟
    api_client.post("/api/v1/scheduling/run", json={"algorithm": "GA_CONTRACT_NET", "seed": 42})
    api_client.post("/api/v1/simulation/step", json={"delta_minutes": 25.0})
    overview = api_client.get("/api/v1/simulation/overview").json()["data"]
    sched_agent = next(a for a in overview["agent_statuses"] if a["agent_id"] == "AGENT_SCHEDULER")
    assert sched_agent["last_active_time"] == 25.0
    assert "16 个订单" in sched_agent["summary"]

    # 3. 注入设备故障后再重置，确认设备不可用窗口与状态均被彻底复位
    api_client.post(
        "/api/v1/events/inject",
        json={
            "event_type": "MACHINE_FAILURE",
            "event_time": 35.0,
            "payload": {"machine_id": "M002", "down_start": 35.0, "down_end": 85.0, "reason": "fault"},
        },
    )
    reset_state = api_client.post("/api/v1/simulation/reset").json()["data"]
    assert reset_state["simulation_time"] == 0.0
    m2 = next(m for m in reset_state["machines"] if m["machine_id"] == "M002")
    assert m2["status"] == "IDLE"
    assert m2["unavailable_windows"] == []


def test_cold_start_step_after_persisted_schedule(api_client: TestClient) -> None:
    """回归验证：模拟后端重启清空内存 SimPy 后，冷启动恢复已入库方案再点步进 +15 不崩溃。"""
    run_resp = api_client.post("/api/v1/scheduling/run", json={"algorithm": "GA_CONTRACT_NET", "seed": 42})
    assert run_resp.status_code == 200

    # 模拟服务端重启：清空内存 SimPy 实例与方案缓存，仅保留数据库里的持久化方案
    runtime_bridge._sim = None
    runtime_bridge.latest_schedule = None
    runtime_bridge.simulation_time = 0.0

    step_resp = api_client.post("/api/v1/simulation/step", json={"delta_minutes": 15.0})
    assert step_resp.status_code == 200
    data = step_resp.json()["data"]
    assert data["simulation_time"] == 15.0
    assert len(data["tasks"]) == 45
    assert any(w["status"] == "BUSY" for w in data["workers"])


def test_single_port_spa_hosting_and_api_isolation(tmp_path: Path) -> None:
    """校验单端口静态托管：浏览器访问返回 Vue SPA 页面，接口与 404 契约保持 JSON 隔离。"""
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    (tmp_path / "index.html").write_text("<!DOCTYPE html><html><body>T21 SPA</body></html>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('ok')", encoding="utf-8")

    app = create_app(frontend_dist_dir=tmp_path)
    with TestClient(app) as client:
        # 1. 默认接口/工具请求 /（无 text/html）仍返回标准 ApiResponse JSON
        api_root = client.get("/")
        assert api_root.status_code == 200
        assert api_root.json()["code"] == 0
        assert "mounted_routers" in api_root.json()["data"]

        # 2. 浏览器访问 / 或任意 Vue Router 前端子路径（带 Accept: text/html）返回 SPA 页面
        html_root = client.get("/", headers={"Accept": "text/html,application/xhtml+xml"})
        assert html_root.status_code == 200
        assert "T21 SPA" in html_root.text

        spa_subroute = client.get("/scheduling", headers={"Accept": "text/html"})
        assert spa_subroute.status_code == 200
        assert "T21 SPA" in spa_subroute.text

        # 3. 静态资源 /assets/* 正常返回
        asset_resp = client.get("/assets/app.js")
        assert asset_resp.status_code == 200
        assert "console.log('ok')" in asset_resp.text

        # 4. 不存在的后端 /api/* 路径即使带 Accept: text/html 也必须返回 JSON 404，绝不能被 SPA 劫持
        api_missing = client.get("/api/v1/not-exist", headers={"Accept": "text/html"})
        assert api_missing.status_code == 404
        assert api_missing.json()["code"] == 4040


def test_factory_reset_restores_benchmark_and_clears_history(api_client: TestClient) -> None:
    """回归验证：一键恢复初始数据会清库并重建 15 订单与空闲产线，重启后端也不会回显旧方案。"""
    # 先写入新增订单、排产方案、扰动事件和对照实验记录
    create_resp = api_client.post(
        "/api/v1/orders",
        json={"product_type": "C", "quantity": 10, "priority": 1, "release_time": 0.0, "due_time": 200.0},
    )
    assert create_resp.status_code == 200
    assert len(api_client.get("/api/v1/orders").json()["data"]) == 16

    sched_resp = api_client.post("/api/v1/scheduling/run", json={"algorithm": "GA_CONTRACT_NET", "seed": 42})
    assert sched_resp.status_code == 200

    evt_resp = api_client.post(
        "/api/v1/events/inject",
        json={
            "event_type": "MACHINE_FAILURE",
            "event_time": 30.0,
            "payload": {"machine_id": "M001", "down_start": 30.0, "down_end": 75.0, "reason": "bearing"},
        },
    )
    assert evt_resp.status_code == 200

    exp_resp = api_client.post("/api/v1/experiments/run", json={"experiment_ids": ["EXP001"], "seed": 42})
    assert exp_resp.status_code == 200
    assert len(api_client.get("/api/v1/experiments/results").json()["data"]) == 2

    # 调用一键恢复初始数据接口
    reset_resp = api_client.post("/api/v1/simulation/factory-reset")
    assert reset_resp.status_code == 200
    reset_state = reset_resp.json()["data"]
    assert reset_state["simulation_time"] == 0.0
    assert len(reset_state["orders"]) == 15
    assert reset_state["tasks"] == []
    assert all(m["status"] == "IDLE" and m["unavailable_windows"] == [] for m in reset_state["machines"])

    # 验证全部历史表已清空且订单恢复为 15 条基准订单
    assert len(api_client.get("/api/v1/orders").json()["data"]) == 15
    assert api_client.get("/api/v1/events").json()["data"] == []
    assert api_client.get("/api/v1/agents/messages").json()["data"] == []
    assert api_client.get("/api/v1/experiments/results").json()["data"] == []

    # 模拟服务冷重启：清空内存后拉取 overview，确认不会再恢复旧方案
    runtime_bridge._sim = None
    runtime_bridge.latest_schedule = None
    overview = api_client.get("/api/v1/simulation/overview").json()["data"]
    assert overview["latest_schedule"] is None
    assert len(overview["state"]["orders"]) == 15
    assert overview["state"]["tasks"] == []


def test_package_release_script_produces_clean_archive(tmp_path: Path) -> None:
    """校验跨盘符打包脚本：默认输出到项目同级目录，包内结构完整且不含缓存/库/环境目录。"""
    from package_release import DEFAULT_ARCHIVE_NAME, DEFAULT_OUTPUT_PATH, PROJECT_ROOT as PACK_ROOT, create_release_archive

    assert DEFAULT_OUTPUT_PATH == PACK_ROOT.parent / DEFAULT_ARCHIVE_NAME
    assert PACK_ROOT not in DEFAULT_OUTPUT_PATH.parents and DEFAULT_OUTPUT_PATH.parent != PACK_ROOT

    zip_path, count = create_release_archive(project_root=PACK_ROOT, output_path=tmp_path / "release.zip")
    assert zip_path.is_file()
    assert count > 20

    with zipfile.ZipFile(zip_path, "r") as zf:
        names = set(zf.namelist())
        assert "T21生产调度系统/一键启动.bat" in names
        assert "T21生产调度系统/backend/app/main.py" in names
        assert "T21生产调度系统/scripts/init_database.py" in names
        assert "T21生产调度系统/data/generated/benchmark_case.json" in names
        assert "T21生产调度系统/frontend/dist/index.html" in names

        forbidden_markers = (".venv", "node_modules", ".git/", "__pycache__", ".pytest_cache")
        for entry in names:
            assert not any(marker in entry for marker in forbidden_markers), f"意外包含排除目录: {entry}"
            assert not entry.endswith((".db", ".pyc", ".zip")), f"意外包含排除文件: {entry}"


def test_agent_workflow_four_roles_and_disturbance_alerts(api_client: TestClient) -> None:
    """回归验证：四类 Agent 完整参与协同工作流且突发故障产生 FAILURE 与重排闭环报文。"""
    run_resp = api_client.post("/api/v1/scheduling/run", json={"algorithm": "GA_CONTRACT_NET", "seed": 42})
    assert run_resp.status_code == 200

    overview_before = api_client.get("/api/v1/simulation/overview").json()["data"]
    msgs = overview_before["agent_messages"]
    senders = {m["sender"] for m in msgs}
    stages = {m["payload"].get("stage") for m in msgs}

    assert any(s.startswith("AGENT_ORDER_") for s in senders)
    assert "AGENT_MATERIAL" in senders
    assert "AGENT_SCHEDULER" in senders
    assert any(s.startswith("AGENT_DEVICE_") for s in senders)
    assert {"ORDER_REQUEST", "MATERIAL_CHECK", "TASK_AWARDED", "SCHEDULE_DISPATCHED"}.issubset(stages)

    accept_msgs = [m for m in msgs if m["message_type"] == "ACCEPT"]
    assert len(accept_msgs) > 0
    assert "start_time" in accept_msgs[0]["payload"] and "end_time" in accept_msgs[0]["payload"]

    # 注入设备故障扰动，确认出现 FAILURE 异常告警与 RESCHEDULE_COMPLETE 重调度完成广播
    evt_resp = api_client.post(
        "/api/v1/events/inject",
        json={
            "event_type": "MACHINE_FAILURE",
            "event_time": 20.0,
            "payload": {"machine_id": "M002", "down_start": 20.0, "down_end": 65.0, "reason": "fault"},
        },
    )
    assert evt_resp.status_code == 200

    overview_after = api_client.get("/api/v1/simulation/overview").json()["data"]
    after_msgs = overview_after["agent_messages"]
    after_types = {m["message_type"] for m in after_msgs}
    after_stages = {m["payload"].get("stage") for m in after_msgs}
    assert "FAILURE" in after_types
    assert {"DISTURBANCE_ALERT", "RESCHEDULE_COMPLETE"}.issubset(after_stages)




