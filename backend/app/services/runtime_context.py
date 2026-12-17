"""T21 运行时协调中枢（Service 层核心运行时上下文：串联数据库仓储、SimPy 仿真、多智能体与算法引擎）。

【模块定位 — 分层解耦】
- 本模块将原接口层里的 `RuntimeBridge` 业务运行时下沉至 `app/services/`，确保 `services/` 不反向依赖 `app/api/`；
- 对外通过单例 `runtime_bridge` 为 `SimulationService`、`SchedulingService`、`EventService`、`ExperimentService`
  提供统一的内存孪生状态维护、方案版本/消息编号管理与数据库落盘编排；
- `data_mode = "real_simulation"`：全面对接成员 B（`ProductionSimulation`）、成员 C（`app.agents`）与成员 D（`app.algorithms` / `app.experiments`）。

【调用方】`SimulationService`、`SchedulingService`、`EventService`、`ExperimentService`（以及兼容导出的 `app/api/_runtime_bridge.py`）。
"""

from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
import sys
import time
from typing import Any
from sqlalchemy.orm import Session
from app.agents import create_agent_context, negotiate_and_optimize
from app.algorithms import (
    assert_schedule_valid,
    optimize as d_optimize,
    reschedule as d_reschedule,
    run_fifo as d_run_fifo,
    run_heuristic as d_run_heuristic,
)
from app.core.constants import (
    AGENT_MATERIAL_ID,
    AGENT_SCHEDULER_ID,
    AlgorithmType,
    EventStatus,
    EventType,
    MachineStatus,
    MessageType,
    OrderStatus,
    TaskStatus,
    make_device_agent_id,
    make_order_agent_id,
)
from app.core.exceptions import BusinessValidationError, NotFoundError
from app.database.repositories import (
    AgentEventRepository,
    ExperimentRepository,
    OrderRepository,
    ResourceRepository,
    ScheduleRepository,
)
from app.experiments import DEFAULT_SCENARIOS, run_batch as d_run_batch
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


def _canonical_task_id(order_id: str, sequence_no: int) -> str:
    """统一任务 ID 口径：全系统固定使用 `<order_id>-S<sequence_no>`（如 `O001-S1`）。

    【为什么要统一？】解码器内部曾按排程先后生成 `T001` 递增编号，导致合同网投标键
    （`O001-S1`）与最终方案任务 ID（`T001`）无法对应。服务层在方案返回前统一改写为
    订单号 + 工序号这一稳定业务主键，保证投标数据、甘特明细、仿真任务与数据库记录使用同一 ID。
    """
    return f"{order_id}-S{sequence_no}"


def _normalize_task_ids(schedule: ScheduleResultSchema) -> ScheduleResultSchema:
    """把算法返回的全部任务（含 Pareto 点）改写为统一的 `<order_id>-S<sequence_no>` 任务 ID。"""
    def _rename(tasks: list[TaskSchema]) -> list[TaskSchema]:
        return [
            t.model_copy(update={"task_id": _canonical_task_id(t.order_id, t.sequence_no)})
            for t in tasks
        ]

    pareto = [
        point.model_copy(update={"tasks": _rename(point.tasks)})
        for point in schedule.pareto_front
    ]
    return schedule.model_copy(update={"tasks": _rename(schedule.tasks), "pareto_front": pareto})


def _assert_task_time_contract(tasks: list[TaskSchema]) -> None:
    """强制校验统一时间口径：`end_time == start_time + setup_time + processing_time`。

    C01/C09 直接按 `[start_time, end_time]` 判定设备重叠与故障窗重叠；若该等式不成立，
    换型段就可能落在校验区间之外而被漏检。因此服务层在返回方案前做一次硬断言。
    """
    for task in tasks:
        if task.start_time is None or task.end_time is None:
            continue
        expected_end = task.start_time + task.setup_time + task.processing_time
        assert abs(task.end_time - expected_end) <= 1e-3, (
            f"任务 {task.task_id} 时间口径不一致: end_time={task.end_time}, "
            f"start_time+setup_time+processing_time={expected_end}"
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

    【给谁用】`SimulationService`、`SchedulingService`、`EventService`、`ExperimentService` 通过全局单例 `runtime_bridge` 调用。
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
        limit: int | None = None,
    ) -> list[TaskSchema]:
        """构造与解码器完全一致的“全部待排工序”任务视图，供合同网 CFP/PROPOSE 招标。

        【修复要点】
        1. 覆盖每个订单的全部工艺工序（不再只取首道工序，也不再截断为 12 条探针）；
        2. 任务 ID 统一为 `<order_id>-S<sequence_no>`，与返回方案、甘特明细和仿真任务 ID 一致；
        3. `start_time` 为含换型的总起点，`end_time = start_time + setup_time + processing_time`（规范 §5.4）。

        :param orders: 参与本轮排产的订单集合。
        :param resources: 当前资源快照（提供工艺路线、机台单件工时与当前仿真时刻）。
        :param limit: 兼容旧调用的可选截断上限；默认 `None` 表示覆盖全部待排任务。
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
            start_time = round(max(resources.current_time, order.release_time), 4)
            for step in steps:
                # 按具备该工序能力的机台取最小单件工时，折算订单批量后的净加工时长。
                compatible_units = [
                    m.processing_times[step.process_id]
                    for m in resources.machines
                    if step.process_id in m.processing_times
                ]
                unit_time = min(compatible_units) if compatible_units else 2.5
                processing_time = round(unit_time * order.quantity, 2)
                setup_time = 0.0  # 具体换型时长由设备 Agent 依据机台当前产品态在投标时计算
                probes.append(
                    TaskSchema(
                        task_id=_canonical_task_id(order.order_id, step.sequence_no),
                        order_id=order.order_id,
                        product_type=order.product_type,
                        process_id=step.process_id,
                        sequence_no=step.sequence_no,
                        setup_time=setup_time,
                        processing_time=processing_time,
                        start_time=start_time,
                        end_time=round(start_time + setup_time + processing_time, 4),
                        status=TaskStatus.WAITING,
                    )
                )
                if limit is not None and len(probes) >= limit:
                    return probes
        return probes

    def ensure_state(self, db: Session) -> SimulationStateSchema:
        """懒加载或只读读取当前真实 SimPy 数字孪生状态快照。

        【执行过程】
        - 若尚未实例化 `self._sim`，从 SQLite 加载全部订单、全厂资源（8 机/工艺/换型/物料/工人）与已有任务，
          初始化真实 `ProductionSimulation`，若数据库已有任务则下发同步状态；
        - 后续直接委托成员 B 的 `get_simulation_state(self._sim)` 返回无副作用的 `SimulationStateSchema`。
        【调用方】`SimulationService`、`SchedulingService`、`EventService`。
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

        【调用方】`SimulationService.reset`、测试夹具初始化环境。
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
        【调用方】`SimulationService.factory_reset`。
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

        【调用方】`SimulationService.start`。
        """
        self.ensure_state(db)
        self.running = True
        if step_minutes > 0:
            return self.step(db, until=self.simulation_time + step_minutes)
        return self.ensure_state(db)

    def stop(self, db: Session) -> SimulationStateSchema:
        """暂停仿真运行开关，保留当前时钟与 SimPy 孪生现场快照不变。

        【调用方】`SimulationService.stop`。
        """
        self.running = False
        return self.ensure_state(db)

    def step(self, db: Session, until: float | None = None, delta_minutes: float = 15.0) -> SimulationStateSchema:
        """驱动成员 B 的 SimPy 离散事件引擎把仿真时钟推进到目标时刻。

        【边界防御】若传入的 `until` 早于当前 `self.simulation_time`，立即抛出 `BusinessValidationError`（HTTP 422）
        防止时间倒流；否则调用 `run_simulation(self._sim, until=target)` 返回更新后的 `SimulationStateSchema`。
        【调用方】`SimulationService.step`、以及事件注入 `inject_event_and_reschedule`。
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

        【调用方】`SimulationService.get_overview`、前端多智能体监控中心卡片展示。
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

        【调用方】`SchedulingService.run_schedule`、`inject_event_and_reschedule`（缺基线兜底）。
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
            # 构造覆盖全部待排工序的合同网招标任务视图，使 candidate_bids 与解码器任务一一对应
            probe_tasks = self._build_probe_tasks(merged_orders, resources)

            def _optimizer(orders=None, resources=None, candidate_bids=None, config=None) -> ScheduleResultSchema:
                """依赖注入适配器：把完整订单集与全量工艺资源快照透传给成员 D 的 optimize。"""
                return d_optimize(
                    merged_orders,
                    resources_snapshot,
                    candidate_bids=candidate_bids,
                    config=config,
                )

            resources_snapshot = resources
            # 将完整资源快照与序列换型矩阵挂载到只读 state 上下文，供 MaterialAgent 与 DeviceAgent 精确核查
            object.__setattr__(state, "_resources_snapshot", resources)
            object.__setattr__(
                state,
                "_setup_map",
                {(r.from_product, r.to_product): r.setup_time for r in resources.changeover_rules},
            )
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

        # 步骤 3：统一任务 ID/时间口径，分配唯一调度版本号，并双重校验 C01~C10 硬约束零违约
        schedule = _normalize_task_ids(schedule)
        _assert_task_time_contract(schedule.tasks)
        schedule = schedule.model_copy(update={"schedule_id": self._next_schedule_id()})
        assert_schedule_valid(schedule, resources, merged_orders)
        assert schedule.assert_passed and len(schedule.violations) == 0, (
            f"调度方案违反硬约束: {[v.detail for v in schedule.violations]}"
        )

        # 步骤 4：持久化方案主表/甘特明细表，以及本轮多智能体合同网协商报文
        ScheduleRepository.save_schedule(db, schedule)
        if negotiation_logs:
            AgentEventRepository.save_messages_bulk(db, negotiation_logs)
            self.agent_messages = (self.agent_messages + negotiation_logs)[-800:]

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

        【调用方】`EventService.inject_event_and_reschedule`。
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

        # 步骤 5：统一任务 ID/时间口径、赋予全局唯一编号并补全真实总墙钟耗时
        reschedule_seconds = round(time.perf_counter() - t_start, 4)
        after_schedule = _normalize_task_ids(comparison.after_schedule).model_copy(
            update={
                "schedule_id": self._next_schedule_id(),
                "runtime_seconds": reschedule_seconds,
            }
        )
        _assert_task_time_contract(after_schedule.tasks)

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

        # 步骤 7：加载扰动后的最新订单/资源，强制断言重调度方案合法后落库并重建 SimPy 实例
        latest_orders = OrderRepository.list_all(db)
        latest_resources = ResourceRepository.load_resource_snapshot(db, current_time=self.simulation_time)
        assert_schedule_valid(after_schedule, latest_resources, latest_orders)
        assert after_schedule.assert_passed and len(after_schedule.violations) == 0, (
            f"重调度方案违反硬约束: {[v.detail for v in after_schedule.violations]}"
        )
        ScheduleRepository.save_schedule(db, after_schedule)
        event.status = EventStatus.PROCESSED
        AgentEventRepository.save_event(db, event, reschedule_seconds=reschedule_seconds)

        self.latest_schedule = after_schedule
        self._rebuild_sim_with_schedule(latest_orders, latest_resources, after_schedule, self.simulation_time)

        # 统一任务 ID 后，按 (order_id, sequence_no) 重新生成受影响任务清单，避免 Txxx 旧编号错位。
        before_by_step = {(t.order_id, t.sequence_no): t for t in before_schedule.tasks}
        after_by_step = {(t.order_id, t.sequence_no): t for t in after_schedule.tasks}
        affected: list[str] = []
        for key, new_task in after_by_step.items():
            old_task = before_by_step.get(key)
            if old_task is None or (
                old_task.machine_id, old_task.start_time, old_task.end_time
            ) != (new_task.machine_id, new_task.start_time, new_task.end_time):
                affected.append(new_task.task_id)
        for key in set(before_by_step) - set(after_by_step):
            affected.append(_canonical_task_id(*key))
        affected_sorted = sorted(set(affected))

        # 步骤 8：补全异常告警与重协商闭环的多智能体通信留痕（设备/物料/订单代理 -> 调度中枢 -> 完成广播）
        disturbance_msgs: list[AgentMessageSchema] = []
        primary_task = affected_sorted[0] if affected_sorted else None
        if parsed_failure is not None:
            disturbance_msgs.append(
                AgentMessageSchema(
                    message_id=self._next_message_id(),
                    sender=make_device_agent_id(parsed_failure.machine_id),
                    receiver=AGENT_SCHEDULER_ID,
                    message_type=MessageType.FAILURE,
                    task_id=primary_task,
                    payload={
                        "stage": "DISTURBANCE_ALERT",
                        "event_id": event_id,
                        "event_type": "MACHINE_FAILURE",
                        "machine_id": parsed_failure.machine_id,
                        "down_start": parsed_failure.down_start,
                        "down_end": parsed_failure.down_end,
                        "reason": parsed_failure.reason,
                        "affected_count": len(affected_sorted),
                    },
                    simulation_time=self.simulation_time,
                )
            )
        elif parsed_shortage is not None:
            disturbance_msgs.append(
                AgentMessageSchema(
                    message_id=self._next_message_id(),
                    sender=AGENT_MATERIAL_ID,
                    receiver=AGENT_SCHEDULER_ID,
                    message_type=MessageType.FAILURE,
                    task_id=primary_task,
                    payload={
                        "stage": "DISTURBANCE_ALERT",
                        "event_id": event_id,
                        "event_type": "MATERIAL_SHORTAGE",
                        "material_id": parsed_shortage.material_id,
                        "shortage_qty": parsed_shortage.shortage_qty,
                        "restock_time": parsed_shortage.restock_time,
                        "restock_qty": parsed_shortage.restock_qty,
                        "affected_count": len(affected_sorted),
                    },
                    simulation_time=self.simulation_time,
                )
            )
        elif parsed_new_order is not None:
            disturbance_msgs.append(
                AgentMessageSchema(
                    message_id=self._next_message_id(),
                    sender=make_order_agent_id(parsed_new_order.order_id),
                    receiver=AGENT_SCHEDULER_ID,
                    message_type=MessageType.INFORM,
                    task_id=f"{parsed_new_order.order_id}-S1",
                    payload={
                        "stage": "URGENT_ORDER_INSERT",
                        "event_id": event_id,
                        "event_type": "NEW_ORDER",
                        "order_id": parsed_new_order.order_id,
                        "product_type": parsed_new_order.product_type,
                        "quantity": parsed_new_order.quantity,
                        "due_time": parsed_new_order.due_time,
                    },
                    simulation_time=self.simulation_time,
                )
            )

        disturbance_msgs.append(
            AgentMessageSchema(
                message_id=self._next_message_id(),
                sender=AGENT_SCHEDULER_ID,
                receiver=AGENT_MATERIAL_ID,
                message_type=MessageType.INFORM,
                task_id=primary_task,
                payload={
                    "stage": "RESCHEDULE_COMPLETE",
                    "event_id": event_id,
                    "schedule_id": after_schedule.schedule_id,
                    "affected_count": len(affected_sorted),
                    "reschedule_seconds": reschedule_seconds,
                },
                simulation_time=self.simulation_time,
            )
        )
        AgentEventRepository.save_messages_bulk(db, disturbance_msgs)
        self.agent_messages = (self.agent_messages + disturbance_msgs)[-800:]

        return comparison.model_copy(
            update={
                "event": event,
                "after_schedule": after_schedule,
                "reschedule_seconds": reschedule_seconds,
                "affected_task_ids": affected_sorted,
            }
        )

    def run_experiments(
        self,
        db: Session,
        experiment_ids: list[str] | None = None,
        seed: int = 42,
    ) -> list[ExperimentRecordSchema]:
        """委托成员 D 批量对照实验引擎 `experiments.run_batch` 执行同种子 FIFO vs GA 实验并持久化。

        【调用方】`ExperimentService.run_experiments`。
        【防脏数据设计】
        - 使用当前数据库订单与无故障干净资源快照的离线副本跑批，避免实时故障窗污染对照实验；
        - 写入新批次前先调用 `ExperimentRepository.clear_all(db)` 清空历史实验记录，防止旧算法残留拉偏均值。
        """
        base_orders = OrderRepository.list_all(db)
        base_resources = ResourceRepository.load_resource_snapshot(db, current_time=0.0)
        for m in base_resources.machines:
            m.status = MachineStatus.IDLE
            m.available_time = 0.0
            m.current_task_id = None
            m.unavailable_windows = []

        web_default_scenarios = [
            ("EXP001", "baseline", 0),
            ("EXP002", "new_order", 1),
            ("EXP003", "machine_failure", 2),
            ("EXP004", "material_shortage", 3),
            ("EXP005", "hybrid", 4),
        ]
        lookup = {eid: (eid, scen, off) for eid, scen, off in DEFAULT_SCENARIOS}
        for item in web_default_scenarios:
            lookup.setdefault(item[0], item)
        if experiment_ids:
            scenarios = [
                next((item for item in web_default_scenarios if item[0] == eid), None)
                or lookup.get(eid)
                or (eid, "baseline", idx)
                for idx, eid in enumerate(experiment_ids)
            ]
        else:
            scenarios = web_default_scenarios

        records = d_run_batch(base_orders, base_resources, seed=seed, scenarios=scenarios)
        ExperimentRepository.clear_all(db)
        ExperimentRepository.save_records_bulk(db, records)
        return records


# 全局单例运行时中枢（供全体 Service 共享状态与版本/事件流水号）
runtime_bridge = RuntimeBridge()
