"""成员 E 后端统一运行时总控与 WebSocket 连接管理模块（已全面对接 B/C/D 真实引擎）。

【模块核心定位 — 系统总枢纽】
本文件将成员 A（SQLite 持久化）、成员 B（SimPy 离散事件仿真）、成员 C（多智能体与合同网协商）、
成员 D（多目标调度、十项约束断言、5 秒内动态重调度与批量对照实验）真正串联到一起，
向外为成员 E 的全部 FastAPI 路由和 Vue 3 前端界面提供统一调用门面：
- `data_mode = "real_simulation"`：彻底取代原过渡预览模式（`adapter_preview`），所有产线状态均由
  成员 B 的 `ProductionSimulation`（SimPy 离散事件内核）真实推进，智能体状态与合同网报文来自
  成员 C 的 `app.agents`，调度/重调度与实验统计来自成员 D 的 `app.algorithms` 与 `app.experiments`；
- 保持原有全部方法名、属性名与返回 Schema 100% 不变，确保前端 5 个视图与 4 组 API 路由无缝升级。

【包含核心组件】
1. `ConnectionManager`：维护全部在线前端页面的 WebSocket 双工连接句柄，异常断线安全清理；
2. `RuntimeBridge`：持有运行中的真实 `ProductionSimulation` 实例、方案缓存、物料事件账本，并协调
   DB 持久化、SimPy 仿真推进、多 Agent 合同网招标、十项硬约束断言及动态重调度前后对比。

【调用方】`app/api/simulation.py`、`app/api/scheduling.py`、`app/api/events.py`、`app/api/experiments.py`。
"""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
import sys
import time
from typing import Any
from fastapi import WebSocket
from sqlalchemy.orm import Session
from app.agents import create_agent_context, negotiate_and_optimize
from app.algorithms import (
    optimize as d_optimize,
    reschedule as d_reschedule,
    run_fifo as d_run_fifo,
    run_heuristic as d_run_heuristic,
)
from app.core.constants import (
    AlgorithmType,
    EventStatus,
    EventType,
    MachineStatus,
    OrderStatus,
    TaskStatus,
)
from app.core.exceptions import BusinessValidationError, NotFoundError
from app.database.repositories import (
    AgentEventRepository,
    ExperimentRepository,
    OrderRepository,
    ResourceRepository,
    ScheduleRepository,
)
from app.experiments import run_batch as d_run_batch
from app.models import (
    AgentMessageModel,
    ChangeoverRuleModel,
    ExperimentResultModel,
    MachineModel,
    MachineProcessModel,
    MaterialArrivalModel,
    MaterialModel,
    OrderModel,
    ProcessModel,
    ProductionTaskModel,
    ProductRouteModel,
    ScheduleDetailModel,
    SchedulePlanModel,
    SimulationEventModel,
    WorkerModel,
)
from app.schemas import (
    AgentMessageSchema,
    AgentStatusSchema,
    BenchmarkCaseSchema,
    DisturbanceEventSchema,
    ExperimentRecordSchema,
    MachineFailurePayloadSchema,
    MaterialArrivalSchema,
    MaterialShortagePayloadSchema,
    NewOrderPayloadSchema,
    OrderSchema,
    ProcessStepSchema,
    RescheduleComparisonSchema,
    ResourceSnapshotSchema,
    ScheduleResultSchema,
    SimulationConfigSchema,
    SimulationStateSchema,
    TaskSchema,
    TimeWindowSchema,
)
from app.simulation import (
    ProductionSimulation,
    apply_schedule,
    create_simulation,
    get_simulation_state,
    inject_simulation_event,
    run_simulation,
)


def _load_benchmark_case() -> BenchmarkCaseSchema:
    """读取项目出厂基准算例 JSON；若磁盘文件缺失则现场按 `seed=42` 生成并落盘。

    【调用方】`RuntimeBridge.factory_reset()`（一键恢复初始数据时重建 15 订单 + 8 设备基准产线）。
    """
    project_root = Path(__file__).resolve().parents[3]
    benchmark_path = project_root / "data" / "generated" / "benchmark_case.json"
    if benchmark_path.is_file():
        raw = json.loads(benchmark_path.read_text(encoding="utf-8"))
        return BenchmarkCaseSchema.model_validate(raw)

    scripts_dir = project_root / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from generate_data import generate_benchmark_case, save_benchmark_case

    case = generate_benchmark_case(seed=42)
    if benchmark_path.parent.exists():
        save_benchmark_case(case, benchmark_path)
    return case


def _seed_benchmark_into_session(db: Session, case: BenchmarkCaseSchema) -> None:
    """在当前数据库会话中按外键依赖拓扑清空全部 15 张表并重新灌入基准算例。

    【为什么采用“按逆外键顺序清行 + 正序重写”，而不是直接 `Base.metadata.drop_all()`？】
    1. 在运行时接口（可能与内存 SQLite `StaticPool` 或并发连接共用连接池）里直接执行 `DROP TABLE` 容易触发表锁；
    2. 按子表到父表的严格顺序 `delete()` 行记录后再按父表到子表写入并 `commit()`，
       既能在 `PRAGMA foreign_keys=ON` 下零报错清库，又能同时完美兼容生产文件库与 pytest 内存隔离库。
    【调用方】`RuntimeBridge.factory_reset()`。
    """
    # 步骤 1：逆外键依赖顺序（先子表、后父表）清空全部 15 张表记录
    clear_order = (
        ScheduleDetailModel,
        ProductionTaskModel,
        SchedulePlanModel,
        AgentMessageModel,
        SimulationEventModel,
        ExperimentResultModel,
        MaterialArrivalModel,
        MachineProcessModel,
        ProductRouteModel,
        ChangeoverRuleModel,
        OrderModel,
        MachineModel,
        MaterialModel,
        WorkerModel,
        ProcessModel,
    )
    for model_cls in clear_order:
        db.query(model_cls).delete()
    db.flush()

    # 步骤 2：正外键依赖顺序重新写入基础配置与 15 张初始待排订单
    process_names = {step.process_id: step.process_name for step in case.resources.process_routes}
    for proc_id, proc_name in sorted(process_names.items()):
        db.add(ProcessModel(process_id=proc_id, process_name=proc_name))
    db.flush()

    for m in case.resources.machines:
        db.add(
            MachineModel(
                machine_id=m.machine_id,
                machine_type=m.machine_type,
                status=m.status.value,
                available_time=m.available_time,
                current_product_type=m.current_product_type,
                current_task_id=m.current_task_id,
                unavailable_windows_json=json.dumps(
                    [w.model_dump(mode="json") for w in m.unavailable_windows],
                    ensure_ascii=False,
                ),
            )
        )
        db.flush()
        for proc_id in m.process_ids:
            db.add(
                MachineProcessModel(
                    machine_id=m.machine_id,
                    process_id=proc_id,
                    unit_processing_time=m.processing_times[proc_id],
                )
            )

    for step in case.resources.process_routes:
        db.add(
            ProductRouteModel(
                product_type=step.product_type,
                sequence_no=step.sequence_no,
                process_id=step.process_id,
                required_skill=step.required_skill,
                required_workers=step.required_workers,
                material_reqs_json=json.dumps(
                    [r.model_dump(mode="json") for r in step.material_requirements],
                    ensure_ascii=False,
                ),
            )
        )

    for rule in case.resources.changeover_rules:
        db.add(
            ChangeoverRuleModel(
                from_product=rule.from_product,
                to_product=rule.to_product,
                setup_time=rule.setup_time,
            )
        )

    for mat in case.resources.materials:
        db.add(
            MaterialModel(
                material_id=mat.material_id,
                material_name=mat.material_name,
                stock_quantity=mat.stock_quantity,
            )
        )
        db.flush()
        for arr in mat.replenishments:
            db.add(
                MaterialArrivalModel(
                    material_id=mat.material_id,
                    arrival_time=arr.arrival_time,
                    quantity=arr.quantity,
                )
            )

    for w in case.resources.workers:
        db.add(
            WorkerModel(
                worker_id=w.worker_id,
                worker_name=w.worker_name,
                skill_types_json=json.dumps(w.skill_types, ensure_ascii=False),
                status=w.status.value,
                available_time=w.available_time,
            )
        )

    for o in case.orders:
        db.add(
            OrderModel(
                order_id=o.order_id,
                product_type=o.product_type,
                quantity=o.quantity,
                priority=o.priority,
                release_time=o.release_time,
                due_time=o.due_time,
                status=o.status.value,
            )
        )

    db.commit()


class ConnectionManager:
    """WebSocket 连接池管理器：维护全部在线前端页面的实时双工连接句柄。

    【给谁用】`simulation.py`（建连与心跳）、`scheduling.py` / `events.py`（排程及重调度广播推送）。
    【为什么单独封装？】避免个别浏览器标签页刷新或意外断线时 `send_json` 报错，影响其他在线客户端或打断正常业务接口。
    """

    def __init__(self) -> None:
        """初始化去重的在线 WebSocket 连接集合。"""
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        """接受前端 WebSocket 握手请求并登记到连接池；由 `/ws/simulation` 调用。"""
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        """安全注销已断开的连接（使用 `discard` 不抛 KeyError）；由断开回调或异常处理调用。"""
        self._connections.discard(websocket)

    async def broadcast_json(self, payload: dict[str, Any]) -> None:
        """向全部在线客户端广播 JSON 事件帧；发送失败的死连接会在循环后统一安全清除。"""
        dead: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)


class RuntimeBridge:
    """全系统运行时协调中枢：整合 A 数据库仓储 + B SimPy 仿真 + C 多智能体 + D 算法与实验。

    【核心状态字段说明】
    - `data_mode`: 固定为 `"real_simulation"`，前端顶栏徽章据此切换显示“真实仿真引擎运行中”；
    - `running`: 仿真运行开关标记；
    - `simulation_time`: 当前数字孪生仿真时钟（仿真分钟，与底层 `self._sim.simulation_time` 严格同步）；
    - `_sim`: 成员 B 的 `ProductionSimulation` 实例，懒加载并在下发新方案或重调度时重建同步；
    - `latest_schedule`: 最近一次生成并校验通过的调度方案缓存；
    - `_material_adjustments`: 累计发生的物料短缺时间账本 `{material_id: [(event_time, -shortage_qty)]}`，
      严格按事件发生时刻扣减而不回溯篡改 `t=0` 历史库存。

    【给谁用】`app/api/simulation.py`、`scheduling.py`、`events.py`、`experiments.py` 通过全局单例 `runtime_bridge` 调用。
    """

    def __init__(self) -> None:
        """初始化真引擎运行时状态与跨请求自增编码计数器。"""
        self.data_mode: str = "real_simulation"
        self.running: bool = False
        self.simulation_time: float = 0.0
        self.latest_schedule: ScheduleResultSchema | None = None
        self.agent_messages: list[AgentMessageSchema] = []
        self._schedule_seq: int = 0
        self._event_seq: int = 0
        self._msg_seq: int = 0
        self._sim: ProductionSimulation | None = None
        # 累计物料事件时刻扣减账本（仅记录负向突发减损；正向紧急补货写入 DB 与 resources.replenishments）
        self._material_adjustments: dict[str, list[tuple[float, float]]] = defaultdict(list)

    def _next_schedule_id(self) -> str:
        """生成全局递增的调度方案版本编码（`SCH001`, `SCH002`...），防止不同算法多次写入 `schedule_plans` 主键冲突。"""
        self._schedule_seq += 1
        return f"SCH{self._schedule_seq:03d}"

    def _next_event_id(self) -> str:
        """生成递增的扰动事件编码（`EVT001`, `EVT002`...）。"""
        self._event_seq += 1
        return f"EVT{self._event_seq:03d}"

    def _next_message_id(self) -> str:
        """生成递增的 Agent 通信报文编码（`MSG0001`, `MSG0002`...）。"""
        self._msg_seq += 1
        return f"MSG{self._msg_seq:04d}"

    def _apply_material_adjustments_to_sim(self, sim: ProductionSimulation) -> None:
        """将当前累计的物料短缺事件账本同步写入新创建的 SimPy 仿真实例中，保证物料流水一致。"""
        for mat_id, items in self._material_adjustments.items():
            if mat_id in sim._material_ledger:
                sim._material_ledger[mat_id].extend(items)

    def _rebuild_sim_with_schedule(
        self,
        orders: list[OrderSchema],
        resources: ResourceSnapshotSchema,
        schedule: ScheduleResultSchema | None,
        target_time: float,
    ) -> ProductionSimulation:
        """基于最新订单/资源重新构造干净的 SimPy 仿真实例并同步推进至当前时钟。

        【为什么下发新方案/重调度后要重建 `ProductionSimulation` 并从 `0 -> target_time` 对齐？】
        1. SimPy `Environment` 在推进过之后已经绑定了旧计划的 `timeout` 与资源请求进程，直接在半途中追加新任务容易与旧未完成进程竞争或重复扣料；
        2. 每次换方案时构造新实例、写入累计负向物料账本、调用 `apply_schedule` 并用 `run_simulation(sim, until=target_time)` 快进到当前时刻，
           能使已完成历史任务与当前在制状态 100% 与新方案严丝合缝且零副作用！
        """
        cfg_res = resources.model_copy(deep=True)
        cfg_res.current_time = 0.0
        sim = create_simulation(
            SimulationConfigSchema(
                seed=42,
                orders=[o.model_copy(deep=True) for o in orders],
                resources=cfg_res,
            )
        )
        self._apply_material_adjustments_to_sim(sim)
        if schedule is not None:
            apply_schedule(sim, schedule)
        if target_time > 0.0:
            run_simulation(sim, until=target_time)
        self._sim = sim
        self.simulation_time = round(sim.simulation_time, 2)
        return sim

    def _build_probe_tasks(
        self,
        orders: list[OrderSchema],
        resources: ResourceSnapshotSchema,
        limit: int = 12,
    ) -> list[TaskSchema]:
        """从待排订单与工艺路线中抽取代表性前置工序列表，供成员 C 合同网广播 CFP/PROPOSE 协商。

        【作用】让 `negotiate_and_optimize` 能基于真实订单工序开展设备竞标与日志留痕，控制消息量同时保证真实可追溯。
        """
        route_map: dict[str, list[ProcessStepSchema]] = defaultdict(list)
        for step in resources.process_routes:
            route_map[step.product_type].append(step)
        for ptype in route_map:
            route_map[ptype].sort(key=lambda s: s.sequence_no)

        probes: list[TaskSchema] = []
        for order in orders:
            steps = route_map.get(order.product_type, [])
            if not steps:
                continue
            step = steps[0]
            probes.append(
                TaskSchema(
                    task_id=f"{order.order_id}-S{step.sequence_no}",
                    order_id=order.order_id,
                    product_type=order.product_type,
                    process_id=step.process_id,
                    sequence_no=step.sequence_no,
                    setup_time=0.0,
                    processing_time=round(order.quantity * 2.5, 2),
                    start_time=order.release_time,
                    end_time=round(order.release_time + order.quantity * 2.5, 2),
                    status=TaskStatus.WAITING,
                )
            )
            if len(probes) >= limit:
                break
        return probes

    def ensure_state(self, db: Session) -> SimulationStateSchema:
        """懒加载或只读读取当前真实 SimPy 数字孪生状态快照。

        【执行过程】
        - 若尚未实例化 `self._sim`，从 SQLite 加载全部订单、全厂资源（8 机/工艺/换型/物料/工人）与已有任务，
          初始化真实 `ProductionSimulation`，若数据库已有任务则下发同步状态；
        - 后续直接委托成员 B 的 `get_simulation_state(self._sim)` 返回无副作用的 `SimulationStateSchema`。
        【调用方】`simulation.py`、`scheduling.py` 全部状态查询路由。
        """
        if self._sim is None:
            orders = OrderRepository.list_all(db)
            snapshot = ResourceRepository.load_resource_snapshot(db, current_time=self.simulation_time)
            sim = create_simulation(
                SimulationConfigSchema(
                    seed=42,
                    orders=orders,
                    resources=snapshot,
                )
            )
            # 冷启动优先恢复数据库最近一套已保存的调度方案，通过 apply_schedule 正式初始化 SimPy 任务运行账本，
            # 防止仅赋值 _tasks 而漏初始化 _task_runtime 导致推进仿真时抛出 KeyError。
            if self.latest_schedule is None:
                recent = ScheduleRepository.list_schedules(db, limit=1)
                if recent:
                    self.latest_schedule = recent[0]
            if self.latest_schedule is not None:
                apply_schedule(sim, self.latest_schedule)
            self._sim = sim
        else:
            # 将通过 /api/v1/orders 新建的数据库订单增量同步进当前 SimPy 实例，避免前端添单后列表不刷新
            db_orders = OrderRepository.list_all(db)
            for o in db_orders:
                if o.order_id not in self._sim._order_by_id:
                    copied = o.model_copy(deep=True)
                    self._sim.orders.append(copied)
                    self._sim._order_by_id[copied.order_id] = copied
        return get_simulation_state(self._sim)

    def reset(self, db: Session) -> SimulationStateSchema:
        """将仿真时钟清零并清空内存运行态缓存，清理数据库遗留故障窗后重建干净 t=0 SimPy 实例。

        【调用方】`POST /api/v1/simulation/reset`、测试夹具初始化环境。
        """
        self.running = False
        self.simulation_time = 0.0
        self.latest_schedule = None
        self.agent_messages = []
        self._material_adjustments = defaultdict(list)

        # 重置时清理数据库里因之前演示遗留的设备故障停机窗与状态，确保下次演示从干净产线起步
        for m in ResourceRepository.list_machines(db):
            if m.unavailable_windows or m.status != MachineStatus.IDLE or m.current_task_id is not None:
                ResourceRepository.update_machine_state(
                    db,
                    m.machine_id,
                    status=MachineStatus.IDLE,
                    available_time=0.0,
                    current_product_type=None,
                    current_task_id=None,
                    unavailable_windows=[],
                )

        orders = OrderRepository.list_all(db)
        snapshot = ResourceRepository.load_resource_snapshot(db, current_time=0.0)
        self._sim = create_simulation(
            SimulationConfigSchema(
                seed=42,
                orders=orders,
                resources=snapshot,
            )
        )
        return get_simulation_state(self._sim)

    def factory_reset(self, db: Session) -> SimulationStateSchema:
        """一键恢复初始基准数据：清空全部历史业务数据并重建出厂 15 订单与 t=0 空闲产线。

        【与 `reset()` 的区别】
        - `reset()` 仅将仿真时钟归零并清除设备故障窗，保留新建订单、历史排产方案、扰动与实验数据；
        - `factory_reset()` 会彻底重置全库 15 张表为初始基准算例，并将方案/事件/消息流水号归零，
          使得刷新网页或重启服务后均从全新演示起点开始。
        【调用方】`POST /api/v1/simulation/factory-reset`。
        """
        case = _load_benchmark_case()
        _seed_benchmark_into_session(db, case)

        self.running = False
        self.simulation_time = 0.0
        self.latest_schedule = None
        self.agent_messages = []
        self._schedule_seq = 0
        self._event_seq = 0
        self._msg_seq = 0
        self._material_adjustments = defaultdict(list)

        orders = OrderRepository.list_all(db)
        snapshot = ResourceRepository.load_resource_snapshot(db, current_time=0.0)
        self._sim = create_simulation(
            SimulationConfigSchema(
                seed=42,
                orders=orders,
                resources=snapshot,
            )
        )
        return get_simulation_state(self._sim)

    def start(self, db: Session, step_minutes: float = 0.0) -> SimulationStateSchema:
        """启动仿真运行标志，若 `step_minutes > 0` 则顺便调用 `step()` 推进对应仿真分钟。

        【调用方】`POST /api/v1/simulation/start`。
        """
        self.ensure_state(db)
        self.running = True
        if step_minutes > 0:
            return self.step(db, until=self.simulation_time + step_minutes)
        return self.ensure_state(db)

    def stop(self, db: Session) -> SimulationStateSchema:
        """暂停仿真运行开关，保留当前时钟与 SimPy 孪生现场快照不变。

        【调用方】`POST /api/v1/simulation/stop`。
        """
        self.running = False
        return self.ensure_state(db)

    def step(self, db: Session, until: float | None = None, delta_minutes: float = 15.0) -> SimulationStateSchema:
        """驱动成员 B 的 SimPy 离散事件引擎把仿真时钟推进到目标时刻。

        【边界防御】若传入的 `until` 早于当前 `self.simulation_time`，立即抛出 `BusinessValidationError`（HTTP 422）
        防止时间倒流；否则调用 `run_simulation(self._sim, until=target)` 返回更新后的 `SimulationStateSchema`。
        【调用方】`POST /api/v1/simulation/step`、以及事件注入 `inject_event_and_reschedule`。
        """
        self.ensure_state(db)
        assert self._sim is not None
        target = until if until is not None else self.simulation_time + delta_minutes
        if target < self.simulation_time:
            raise BusinessValidationError("目标仿真时刻不能早于当前仿真时间")

        state = run_simulation(self._sim, until=target)
        self.simulation_time = round(state.simulation_time, 2)
        return state

    def get_agent_statuses(self, db: Session) -> list[AgentStatusSchema]:
        """调用成员 C `create_agent_context(state)` 实时构造四类实例化 Agent 状态清单。

        【调用方】`GET /api/v1/simulation/overview`、前端多智能体监控中心卡片展示。
        """
        state = self.ensure_state(db)
        context = create_agent_context(state)
        return context.agents

    def run_schedule(
        self,
        db: Session,
        algorithm: AlgorithmType = AlgorithmType.GA_CONTRACT_NET,
        seed: int = 42,
        apply_to_simulation: bool = True,
    ) -> ScheduleResultSchema:
        """调度运行总编排：协同成员 C 合同网与成员 D 优化算法求解，并同步下发至成员 B 仿真器。

        【分流策略】
        - `FIFO`：直接调用成员 D `run_fifo`；
        - `HEURISTIC`：直接调用成员 D `run_heuristic`；
        - `GA_CONTRACT_NET` / `NSGA2`：先由成员 C `negotiate_and_optimize` 完成 `CFP -> PROPOSE -> ACCEPT/REJECT -> INFORM`
          合同网交互，再通过注入的成员 D `optimize` 产出带 Pareto 前沿的全局最优解；
        - 全部分支产出方案后，统一分配递增 `schedule_id`、强制断言 `assert_passed`、持久化方案与报文至 SQLite，
          最后当 `apply_to_simulation=True` 时重建并同步 SimPy 孪生实例。

        【调用方】`POST /api/v1/scheduling/run`、`inject_event_and_reschedule`（缺基线兜底）。
        """
        # 步骤 1：获取当前仿真订单进度，并加载数据库静态工艺/换型/物料/人员快照（合并内存故障窗与补货）
        state = self.ensure_state(db)
        orders = OrderRepository.list_all(db)
        # 保留内存中的最新订单状态（或追加的新订单），避免丢掉尚未结束的仿真进度
        mem_order_map = {o.order_id: o for o in state.orders}
        merged_orders: list[OrderSchema] = []
        seen_oid: set[str] = set()
        for o in orders:
            merged_orders.append(mem_order_map.get(o.order_id, o).model_copy(deep=True))
            seen_oid.add(o.order_id)
        for o in state.orders:
            if o.order_id not in seen_oid:
                merged_orders.append(o.model_copy(deep=True))

        resources = ResourceRepository.load_resource_snapshot(db, current_time=self.simulation_time)
        # 将内存中可能存在的设备最新故障窗与在途补货同步到求解资源快照
        mem_machine_map = {m.machine_id: m for m in state.machines}
        for m in resources.machines:
            if m.machine_id in mem_machine_map:
                m.unavailable_windows = deepcopy(mem_machine_map[m.machine_id].unavailable_windows)
                m.status = mem_machine_map[m.machine_id].status

        cfg = {
            "algorithm": algorithm,
            "seed": seed,
            "material_adjustments": {k: list(v) for k, v in self._material_adjustments.items()},
        }
        negotiation_logs: list[AgentMessageSchema] = []

        # 步骤 2：按所选算法路由至成员 D（及 GA/NSGA2 场景下的成员 C 合同网协同）
        if algorithm == AlgorithmType.FIFO:
            schedule = d_run_fifo(merged_orders, resources, config=cfg)
        elif algorithm == AlgorithmType.HEURISTIC:
            schedule = d_run_heuristic(merged_orders, resources, config=cfg)
        else:
            # 构造合同网前置招标任务视图，同时在优化器闭包里把完整 orders 与含工艺路线的 resources 传给成员 D
            probe_tasks = self._build_probe_tasks(merged_orders, resources, limit=12)

            def _optimizer(orders=None, resources=None, candidate_bids=None, config=None) -> ScheduleResultSchema:
                """依赖注入适配器：把完整订单集与全量工艺资源快照透传给成员 D 的 optimize。"""
                return d_optimize(
                    merged_orders,
                    resources_snapshot,
                    candidate_bids=candidate_bids,
                    config=config,
                )

            resources_snapshot = resources
            schedule, raw_logs = negotiate_and_optimize(
                probe_tasks,
                state,
                _optimizer,
                config=cfg,
            )
            # 重新分配全局递增 message_id，防止多次排程时触发 agent_messages.message_id 唯一键冲突
            for msg in raw_logs:
                negotiation_logs.append(
                    msg.model_copy(update={"message_id": self._next_message_id()})
                )

        # 步骤 3：分配唯一调度版本号并严格断言 C01~C10 硬约束零违约
        schedule = schedule.model_copy(update={"schedule_id": self._next_schedule_id()})
        assert schedule.assert_passed and len(schedule.violations) == 0, (
            f"调度方案违反硬约束: {[v.detail for v in schedule.violations]}"
        )

        # 步骤 4：持久化方案主表/甘特明细表，以及本轮多智能体合同网协商报文
        ScheduleRepository.save_schedule(db, schedule)
        if negotiation_logs:
            AgentEventRepository.save_messages_bulk(db, negotiation_logs)
            self.agent_messages = (self.agent_messages + negotiation_logs)[-300:]

        # 步骤 5：下发到 SimPy 离散事件引擎并更新内存基线方案缓存
        if apply_to_simulation:
            for o in merged_orders:
                if o.status == OrderStatus.PENDING:
                    o.status = OrderStatus.SCHEDULED
            self.latest_schedule = schedule
            self._rebuild_sim_with_schedule(merged_orders, resources, schedule, self.simulation_time)

        return schedule

    def inject_event_and_reschedule(
        self,
        db: Session,
        event_type: EventType,
        event_time: float,
        payload: dict[str, Any],
    ) -> RescheduleComparisonSchema:
        """动态扰动注入与 `<5s` 滚动重调度闭环（串联 B 仿真事件注入 + D 局部重排 + A 数据库持久化）。

        【关键防重复入账顺序（架构坑点提示）】
        成员 D 的 `reschedule(state, before_schedule, event, pre_resources)` 内部会自动把本次 `event`
        追加到自己的工作副本（例如给故障设备追加停机窗、给新插单并入订单列表、给物料挂账扣减与补货）。
        因此：
        1. 必须先在写入 DB **之前** 抓取 `pre_state` 和 `pre_resources` 传入 `d_reschedule`，避免同一份补货/故障窗被叠加两次；
        2. `d_reschedule` 完成并确认全约束合法后，再把新订单 / 机器故障窗 / 补货计划正式落库至 SQLite，
           最后把结果重建同步到真实 SimPy 仿真实例 `self._sim`。

        【调用方】`POST /api/v1/events/inject`。
        """
        t_start = time.perf_counter()
        self.ensure_state(db)
        if self.latest_schedule is None:
            self.run_schedule(db, algorithm=AlgorithmType.GA_CONTRACT_NET, apply_to_simulation=True)

        assert self.latest_schedule is not None
        before_schedule = self.latest_schedule

        # 步骤 1：如果扰动发生在未来时刻，先驱动 SimPy 引擎将产线时钟演进到事件爆发瞬间
        if event_time > self.simulation_time:
            self.step(db, until=event_time)

        assert self._sim is not None
        pre_state = get_simulation_state(self._sim)
        pre_resources = ResourceRepository.load_resource_snapshot(db, current_time=self.simulation_time)
        # 将当前时刻内存设备的最新故障窗同步给重调度前置资源快照
        sim_machine_map = {m.machine_id: m for m in pre_state.machines}
        for m in pre_resources.machines:
            if m.machine_id in sim_machine_map:
                m.unavailable_windows = deepcopy(sim_machine_map[m.machine_id].unavailable_windows)
                m.status = sim_machine_map[m.machine_id].status

        # 步骤 2：校验扰动载荷合法性与目标实体存在性（不提前写入 DB，避免与 D.reschedule 重复叠加）
        parsed_new_order: OrderSchema | None = None
        parsed_failure: MachineFailurePayloadSchema | None = None
        parsed_shortage: MaterialShortagePayloadSchema | None = None

        if event_type == EventType.NEW_ORDER:
            parsed_new_order = NewOrderPayloadSchema.model_validate(payload).order
        elif event_type == EventType.MACHINE_FAILURE:
            parsed_failure = MachineFailurePayloadSchema.model_validate(payload)
            if not any(m.machine_id == parsed_failure.machine_id for m in pre_resources.machines):
                raise NotFoundError(f"故障设备 {parsed_failure.machine_id} 不存在")
        elif event_type == EventType.MATERIAL_SHORTAGE:
            parsed_shortage = MaterialShortagePayloadSchema.model_validate(payload)
            if not any(m.material_id == parsed_shortage.material_id for m in pre_resources.materials):
                raise NotFoundError(f"短缺物料 {parsed_shortage.material_id} 不存在")

        event_id = self._next_event_id()
        event = DisturbanceEventSchema(
            event_id=event_id,
            event_type=event_type,
            event_time=event_time,
            payload=payload,
            status=EventStatus.PENDING,
        )

        # 步骤 3：调用成员 B 的 inject_simulation_event 在真实 SimPy 内核受理扰动事件
        inject_simulation_event(self._sim, event)

        # 步骤 4：调用成员 D 的 reschedule 在冻结 COMPLETED/非故障 RUNNING 的前提下快速产出前后对比
        prior_adjustments = {k: list(v) for k, v in self._material_adjustments.items()}
        comparison = d_reschedule(
            pre_state,
            before_schedule,
            event,
            pre_resources,
            config={"seed": 42, "material_adjustments": prior_adjustments},
        )

        # 步骤 5：为重调度方案赋予全局唯一编号、确认硬约束断言通过并补全真实总墙钟耗时
        reschedule_seconds = round(time.perf_counter() - t_start, 4)
        after_schedule = comparison.after_schedule.model_copy(
            update={
                "schedule_id": self._next_schedule_id(),
                "runtime_seconds": reschedule_seconds,
            }
        )
        assert after_schedule.assert_passed and len(after_schedule.violations) == 0, (
            f"重调度方案违反硬约束: {[v.detail for v in after_schedule.violations]}"
        )

        # 步骤 6：正式把扰动带来的永久性状态变动写入 SQLite，并更新内存物料历史账本
        if parsed_new_order is not None:
            if OrderRepository.get_by_id(db, parsed_new_order.order_id) is None:
                OrderRepository.create(db, parsed_new_order)
        elif parsed_failure is not None:
            target_m = next(m for m in pre_resources.machines if m.machine_id == parsed_failure.machine_id)
            win = TimeWindowSchema(
                start_time=parsed_failure.down_start,
                end_time=parsed_failure.down_end,
                reason=parsed_failure.reason,
            )
            target_m.unavailable_windows.append(win)
            if parsed_failure.down_start <= self.simulation_time < parsed_failure.down_end:
                target_m.status = MachineStatus.DOWN
            ResourceRepository.update_machine_state(
                db,
                parsed_failure.machine_id,
                status=target_m.status,
                unavailable_windows=target_m.unavailable_windows,
            )
        elif parsed_shortage is not None:
            self._material_adjustments[parsed_shortage.material_id].append(
                (event_time, -parsed_shortage.shortage_qty)
            )
            if parsed_shortage.restock_qty > 0:
                arr = MaterialArrivalSchema(
                    arrival_time=parsed_shortage.restock_time,
                    quantity=parsed_shortage.restock_qty,
                )
                ResourceRepository.add_material_arrival(db, parsed_shortage.material_id, arr)

        # 步骤 7：持久化重调度方案、更新事件状态为 PROCESSED，并重建同步 SimPy 仿真实例
        ScheduleRepository.save_schedule(db, after_schedule)
        event.status = EventStatus.PROCESSED
        AgentEventRepository.save_event(db, event, reschedule_seconds=reschedule_seconds)

        latest_orders = OrderRepository.list_all(db)
        latest_resources = ResourceRepository.load_resource_snapshot(db, current_time=self.simulation_time)
        self.latest_schedule = after_schedule
        self._rebuild_sim_with_schedule(latest_orders, latest_resources, after_schedule, self.simulation_time)

        return comparison.model_copy(
            update={
                "event": event,
                "after_schedule": after_schedule,
                "reschedule_seconds": reschedule_seconds,
            }
        )

    def run_experiments(
        self,
        db: Session,
        experiment_ids: list[str] | None = None,
        seed: int = 42,
    ) -> list[ExperimentRecordSchema]:
        """委托成员 D 批量对照实验引擎 `experiments.run_batch` 执行同种子 FIFO vs GA 实验并持久化。

        【调用方】`POST /api/v1/experiments/run`。
        """
        base_orders = OrderRepository.list_all(db)
        base_resources = ResourceRepository.load_resource_snapshot(db, current_time=0.0)

        default_scenarios = [
            ("EXP001", "baseline", 0),
            ("EXP002", "baseline", 1),
            ("EXP003", "new_order", 2),
            ("EXP004", "machine_failure", 3),
            ("EXP005", "material_shortage", 4),
        ]
        if experiment_ids:
            scenarios = [item for item in default_scenarios if item[0] in experiment_ids] or [
                (eid, "baseline", idx) for idx, eid in enumerate(experiment_ids)
            ]
        else:
            scenarios = default_scenarios

        records = d_run_batch(base_orders, base_resources, seed=seed, scenarios=scenarios)
        ExperimentRepository.save_records_bulk(db, records)
        return records


# 全局单例 WebSocket 连接管理器与已对接 B/C/D 真引擎的运行时中枢
ws_manager = ConnectionManager()
runtime_bridge = RuntimeBridge()
