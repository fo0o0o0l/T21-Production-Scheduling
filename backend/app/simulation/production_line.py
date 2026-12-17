# -*- coding: utf-8 -*-
"""成员 B —— 数字孪生产线 SimPy 离散事件仿真引擎（自包含实现）。

【模块定位】
本文件是成员 B（数字孪生与仿真负责人）的核心实现，严格遵循《T21 项目开发总规范 V1.1》：
- 目录边界：只位于 backend/app/simulation/，不越界修改 A 负责的 schemas/database/services，
  也不触碰 E 负责的 api/frontend；
- 依赖边界：只依赖 A 提供的公共契约（app.schemas / app.core.constants）与第三方库 SimPy，
  **不依赖任何私有 engine 内核，也不 import agents / algorithms / database**；
- 硬性要求（规范 §7.1）：必须通过 SimPy ``Environment``、``Resource`` 与事件进程推进，
  严禁只用 Python 循环改字典伪装仿真。因此本模块为每台设备、每名工人各建一个
  ``simpy.Resource``，并为每道工序注册一个 ``simpy`` 事件进程，真实地执行：
  换型等待、物料扣减与到货补货、人员占用与释放、设备故障停机四大物理行为。

【给谁用】
- 规范 §7.1 的五个强类型入口（定义在 environment.py）：create_simulation / apply_schedule /
  run_simulation / get_simulation_state / inject_simulation_event；
- 后续 A 集成时，可调用本类的 :meth:`to_runtime_payload` 把"真实孪生状态"喂给 E 的
  RuntimeBridge / WebSocket 推送，逐步替换其 ``adapter_preview`` 过渡实现（提供平滑接入点）。

【核心数据流】
    SimulationConfigSchema(订单 + 资源)
      -> ProductionSimulation.__init__          建立 SimPy 环境与资源副本
      -> apply_schedule(ScheduleResultSchema)    登记工序计划、初始化事件进程
      -> run_until(t)                            SimPy 推进，进程内更新任务/物料/资源状态
      -> get_state()                             汇总为 SimulationStateSchema 只读快照
      -> inject_event(DisturbanceEventSchema)    注入三类扰动并识别受影响任务

【时间口径】沿用公共 TaskSchema 约定：``start_time`` 为净加工起点，
换型 ``setup_time`` 发生在 ``[start_time - setup_time, start_time]``；本仿真在计划起点前
先推进换型等待，再推进净加工，确保甘特图与仿真物理行为一致。
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import simpy

from app.core.constants import (
    EventType,
    MachineStatus,
    OrderStatus,
    TaskStatus,
    WorkerStatus,
)
from app.schemas import (
    DisturbanceEventSchema,
    EventInjectionResultSchema,
    MachineSchema,
    MaterialSchema,
    OrderSchema,
    ProcessStepSchema,
    ScheduleResultSchema,
    SimulationConfigSchema,
    SimulationStateSchema,
    TaskSchema,
    TimeWindowSchema,
    WorkerSchema,
)

# 浮点比较容差：用于判定仿真时刻是否落在某个时间区间内，避免 1e-9 级误差误判。
_EPS = 1e-6


class ProductionSimulation:
    """数字孪生产线对象：持有 SimPy 环境、资源运行时副本、工序进程与实时状态账本。

    设计要点：SimPy 是"事件驱动"的，只有在事件点（timeout / request）才会推进时钟并回调。
    因此本类把"任意时刻的系统状态"拆成两部分维护：
    1. 事件进程内部即时写入 ``_task_runtime``（任务状态）与 ``_material_ledger``（物料流水）；
    2. ``get_state()`` 读取这些账本 + 当前 ``env.now`` 反推设备/人员/订单的实时状态，
       保证在任意 ``until`` 时刻调用都能得到自洽快照，而不依赖进程恰好在该时刻回调。
    """

    def __init__(self, config: SimulationConfigSchema) -> None:
        """用标准算例配置初始化仿真；对所有资源做深拷贝，避免污染 A 的公共契约对象。

        :param config: 由 A 的 ``SimulationConfigSchema`` 提供的订单集 + 资源快照 + 随机种子。
        """
        self.config: SimulationConfigSchema = config
        # 每次新建仿真都创建一个全新的离散事件环境，保证多次 create_simulation 互不干扰。
        self.env = simpy.Environment()
        self.simulation_time: float = 0.0

        # ---- 运行时资源副本（深拷贝，仿真期间可安全改写状态）----
        self.machines: list[MachineSchema] = deepcopy(config.resources.machines)
        self.workers: list[WorkerSchema] = deepcopy(config.resources.workers)
        self.materials: list[MaterialSchema] = deepcopy(config.resources.materials)
        self.process_routes: list[ProcessStepSchema] = deepcopy(config.resources.process_routes)
        self.changeover_rules = deepcopy(config.resources.changeover_rules)
        self.orders: list[OrderSchema] = deepcopy(config.orders)

        # ---- 快速索引：把线性列表转成 O(1) 字典，供事件进程高频查询 ----
        self._machine_by_id: dict[str, MachineSchema] = {m.machine_id: m for m in self.machines}
        self._worker_by_id: dict[str, WorkerSchema] = {w.worker_id: w for w in self.workers}
        self._material_by_id: dict[str, MaterialSchema] = {m.material_id: m for m in self.materials}
        self._order_by_id: dict[str, OrderSchema] = {o.order_id: o for o in self.orders}
        self._route_map: dict[tuple[str, int], ProcessStepSchema] = {
            (s.product_type, s.sequence_no): s for s in self.process_routes
        }
        self._setup_map: dict[tuple[str, str], float] = {
            (r.from_product, r.to_product): r.setup_time for r in self.changeover_rules
        }

        # ---- SimPy 资源句柄：每台设备、每名工人各一个容量为 1 的独占资源 ----
        self._machine_resources: dict[str, simpy.Resource] = {}
        self._worker_resources: dict[str, simpy.Resource] = {}

        # ---- 统计账本 ----
        # task_id -> 该工序的运行时状态字典（status / machine / workers / actual_end ...）
        self._task_runtime: dict[str, dict[str, Any]] = {}
        # material_id -> [(时刻, 增减量)]，正数=到货补货，负数=工序消耗/事件短缺
        self._material_ledger: dict[str, list[tuple[float, float]]] = {}
        for mat in self.materials:
            self._material_ledger[mat.material_id] = []
        # 已注入的扰动事件（供 run 前预登记故障进程，也供状态查询）
        self._injected_events: list[DisturbanceEventSchema] = []
        # 当前已下发但未开工的原计划任务快照
        self._tasks: list[TaskSchema] = []
        # task_id -> 任务快照的快速索引，供故障中断时回写剩余工时
        self._task_by_id: dict[str, TaskSchema] = {}
        # task_id -> 对应的 SimPy 加工进程句柄，供故障事件真实打断该进程
        self._task_processes: dict[str, simpy.Process] = {}
        # machine_id -> 当前正在该设备上执行的 task_id（每台设备同一时刻至多一个）
        self._running_task_by_machine: dict[str, str] = {}
        # 事件进程是否已构建（惰性构建：允许 run 之前先 inject_event）
        self._processes_built: bool = False
        # 记录每台设备已加工的产品序列，供换型时间判定（同类产品连续生产换型为 0）
        self._machine_last_product: dict[str, str | None] = {}

    # ------------------------------------------------------------------
    # 规范 §7.1 入口一：下发调度方案
    # ------------------------------------------------------------------
    def apply_schedule(self, schedule: ScheduleResultSchema) -> int:
        """把一个调度/重调度方案下发给产线，登记所有工序任务并重置事件进程。

        下发即"取消旧的未开工计划"：本方法用新方案的任务列表整体替换旧 ``_tasks``，
        清空任务状态账本并置 ``_processes_built=False``，因此下一次 :meth:`run_until`
        会按新计划重建全部 SimPy 进程（旧进程随环境一起作废）。

        :param schedule: A/E/D 产出的标准调度方案。
        :return: 成功登记的工序数量。
        """
        self._tasks = [t.model_copy(deep=True) for t in schedule.tasks]
        self._task_by_id = {t.task_id: t for t in self._tasks}
        # 重置任务运行时账本：未开工工序默认 SCHEDULED；设备累计产品序列清零。
        self._task_runtime.clear()
        self._machine_last_product.clear()
        # 旧方案的加工进程句柄与在制设备占用关系一并作废，避免故障事件误打断新方案任务。
        self._task_processes.clear()
        self._running_task_by_machine.clear()
        for task in self._tasks:
            self._task_runtime[task.task_id] = {
                "status": TaskStatus.SCHEDULED.value,
                "machine_id": task.machine_id,
                "worker_ids": list(task.worker_ids),
                "actual_start": None,
                "actual_end": None,
            }
        # 方案变化后需要重建 SimPy 进程（惰性，在 run_until 中完成）。
        self._processes_built = False
        return len(self._tasks)

    # ------------------------------------------------------------------
    # 规范 §7.1 入口二/三：推进仿真与只读状态
    # ------------------------------------------------------------------
    def run_until(self, until: float) -> dict[str, Any]:
        """用 SimPy 把仿真时钟推进到 ``until``（仿真分钟），并同步仿真时钟。

        首次调用会惰性构建所有事件进程（设备/人员资源、补货进程、工序加工进程、故障停机进程），
        随后调用 ``env.run`` 让 SimPy 内核逐个触发事件直到目标时刻。SimPy 保证时钟单调递增。

        :param until: 目标仿真分钟，必须 >= 当前仿真时刻。
        :return: 内部诊断字典（执行记录 / 快照数 / 事件数），供调试与端到端联调脚本使用。
        """
        if until < self.simulation_time - _EPS:
            # 与 A 的 RuntimeBridge.step 保持一致：仿真时间严禁倒流。
            raise ValueError("目标仿真时刻不能早于当前仿真时间")
        if not self._processes_built:
            self._build_processes()
        self.env.run(until=until)
        self.simulation_time = round(self.env.now, 4)
        # 把运行时状态回写到资源副本，保证 get_state 读到的是推进后的最新值。
        self._sync_runtime_resources()
        return {
            "records": len(self._tasks),
            "snapshots": 1,
            "events": len(self._injected_events),
            "simulation_time": self.simulation_time,
        }

    def get_state(self) -> SimulationStateSchema:
        """只读生成当前数字孪生快照；本方法不推进 SimPy、不修改任何内部账本（无副作用）。

        :return: 与 A 的 ``SimulationStateSchema`` 完全一致的状态快照。
        """
        now = self.env.now
        active = self._active_task_map(now)  # task_id -> 处于 RUNNING 的任务

        # ---- 设备状态：命中故障窗优先 DOWN，否则按在制任务判 BUSY / IDLE ----
        machine_states: list[MachineSchema] = []
        for m in self.machines:
            in_fault = self._in_fault_window(m, now)
            busy_task = next((t for t in active.values() if t.machine_id == m.machine_id), None)
            if in_fault:
                m.status = MachineStatus.DOWN
                m.current_task_id = None
            elif busy_task is not None:
                m.status = MachineStatus.BUSY
                m.current_task_id = busy_task.task_id
                m.current_product_type = busy_task.product_type
            else:
                m.status = MachineStatus.IDLE
                m.current_task_id = None
            machine_states.append(m.model_copy(deep=True))

        # ---- 人员状态：被在制任务占用的工人标 BUSY，其余 IDLE ----
        busy_workers = {wid for t in active.values() for wid in t.worker_ids}
        worker_states: list[WorkerSchema] = []
        for w in self.workers:
            w.status = WorkerStatus.BUSY if w.worker_id in busy_workers else WorkerStatus.IDLE
            worker_states.append(w.model_copy(deep=True))

        # ---- 物料状态：期初库存 + 截至 now 的累计流水（到货为正、消耗/短缺为负）----
        material_states: list[MaterialSchema] = []
        for mat in self.materials:
            level = mat.stock_quantity + sum(
                delta for t, delta in self._material_ledger[mat.material_id] if t <= now + _EPS
            )
            snapshot = mat.model_copy(deep=True)
            snapshot.stock_quantity = round(max(0.0, level), 4)
            material_states.append(snapshot)

        # ---- 任务状态：直接取事件进程写入的运行时账本（无事件点处保持上一状态）----
        task_states: list[TaskSchema] = []
        for t in self._tasks:
            rt = self._task_runtime.get(t.task_id, {})
            snap = t.model_copy(deep=True)
            snap.status = TaskStatus(rt.get("status", TaskStatus.SCHEDULED.value))
            if rt.get("actual_start") is not None:
                snap.start_time = rt["actual_start"]
            if rt.get("actual_end") is not None:
                snap.end_time = rt["actual_end"]
            task_states.append(snap)

        # ---- 订单状态：按旗下工序完成度聚合 ----
        order_states: list[OrderSchema] = []
        for o in self.orders:
            o_tasks = [t for t in task_states if t.order_id == o.order_id]
            o_snap = o.model_copy(deep=True)
            if o_tasks and all(t.status == TaskStatus.COMPLETED for t in o_tasks):
                o_snap.status = OrderStatus.COMPLETED
            elif any(t.status in (TaskStatus.RUNNING, TaskStatus.COMPLETED) for t in o_tasks):
                o_snap.status = OrderStatus.PROCESSING
            elif o_tasks:
                o_snap.status = OrderStatus.SCHEDULED
            order_states.append(o_snap)

        return SimulationStateSchema(
            simulation_time=round(now, 4),
            machines=machine_states,
            orders=order_states,
            tasks=task_states,
            materials=material_states,
            workers=worker_states,
        )

    # ------------------------------------------------------------------
    # 规范 §7.1 入口四：三类扰动事件注入
    # ------------------------------------------------------------------
    def inject_event(self, event: DisturbanceEventSchema) -> EventInjectionResultSchema:
        """向数字孪生环境注入三类扰动，更新真实资源状态并识别直接受影响的工序。

        支持类型（与 A 的 ``EventType`` 枚举一致）：
        - ``MACHINE_FAILURE``：在目标设备写入不可用时间窗，标红设备；若故障已开始，
          立即向该设备上正在加工的 SimPy 进程投递中断，把任务置为 INTERRUPTED 并按
          剩余工时改写快照，同时找出该时段占用该设备的任务作为受影响集；
        - ``MATERIAL_SHORTAGE``：在事件时刻挂账物料扣减（可选追加一笔紧急补货到货）；
        - ``NEW_ORDER``：把一个新订单并入订单池，供后续方案重排时纳入。

        :param event: A/E 的标准扰动事件信封。
        :return: 仿真内核的即时受理回执 ``EventInjectionResultSchema``。
        """
        event_type = event.event_type
        payload = event.payload or {}
        affected: list[str] = []
        interrupted: list[str] = []
        accepted = True
        message = "事件已注入数字孪生环境"

        if event_type == EventType.MACHINE_FAILURE:
            machine_id = str(payload.get("machine_id", ""))
            target = self._machine_by_id.get(machine_id)
            if target is None:
                accepted = False
                message = f"故障设备 {machine_id} 不存在，事件未受理"
            else:
                start = float(payload.get("down_start", event.event_time))
                end = float(payload.get("down_end", start + 1.0))
                reason = str(payload.get("reason", "MACHINE_FAILURE"))
                target.unavailable_windows.append(
                    TimeWindowSchema(start_time=start, end_time=end, reason=reason)
                )
                if start <= event.event_time < end:
                    target.status = MachineStatus.DOWN
                # 找出计划在该故障窗内占用此设备的任务，作为"受影响"上报给重调度模块。
                affected = [
                    t.task_id
                    for t in self._tasks
                    if t.machine_id == machine_id
                    and t.start_time is not None
                    and t.end_time is not None
                    and not (t.end_time <= start + _EPS or t.start_time >= end - _EPS)
                ]
        elif event_type == EventType.MATERIAL_SHORTAGE:
            material_id = str(payload.get("material_id", ""))
            if material_id not in self._material_by_id:
                accepted = False
                message = f"短缺物料 {material_id} 不存在，事件未受理"
            else:
                shortage = float(payload.get("shortage_qty", 0.0))
                # 关键防坑：扣减挂在事件时刻，绝不回溯扣减 t=0 期初库存，避免历史任务假报错。
                self._material_ledger[material_id].append((event.event_time, -shortage))
                restock_qty = float(payload.get("restock_qty", 0.0))
                if restock_qty > 0:
                    restock_time = float(payload.get("restock_time", event.event_time))
                    self._material_ledger[material_id].append((restock_time, restock_qty))
                # 物料短缺影响所有用到该物料的在制/待制工序。
                affected = [
                    t.task_id
                    for t in self._tasks
                    if self._task_uses_material(t, material_id)
                ]
        elif event_type == EventType.NEW_ORDER:
            order_data = payload.get("order")
            if not isinstance(order_data, dict):
                accepted = False
                message = "NEW_ORDER 缺少 order 载荷，事件未受理"
            else:
                new_order = OrderSchema.model_validate(order_data)
                if new_order.order_id not in self._order_by_id:
                    self.orders.append(new_order)
                    self._order_by_id[new_order.order_id] = new_order
                message = f"新订单 {new_order.order_id} 已并入订单池"
        else:
            accepted = False
            message = f"不支持的事件类型 {event_type}，事件未受理"

        if accepted:
            self._injected_events.append(event)
            # 故障进程需要在进程构建时登记；若进程已构建（仿真已推进），即时写入状态即可。
            if event_type == EventType.MACHINE_FAILURE and self._processes_built:
                machine_id = str(payload.get("machine_id", ""))
                start = float(payload.get("down_start", event.event_time))
                end = float(payload.get("down_end", start + 1.0))
                self.env.process(self._late_fault_process(machine_id, start, end))
                # 故障已开始时，立即真实打断该设备上正在加工的 RUNNING 任务（规范 §7.0）。
                if start <= self.env.now + _EPS and self.env.now < end - _EPS:
                    interrupted_id = self._interrupt_running_task(machine_id, self.env.now)
                    if interrupted_id is not None:
                        interrupted.append(interrupted_id)
            # 被中断的任务同时属于"需要重排的受影响任务"，合并去重后返回。
            if interrupted:
                affected = list(dict.fromkeys([*affected, *interrupted]))

        return EventInjectionResultSchema(
            event_id=event.event_id,
            accepted=accepted,
            simulation_time=round(event.event_time, 4),
            affected_task_ids=affected,
            interrupted_task_ids=interrupted,
            message=message,
        )

    # ------------------------------------------------------------------
    # 供 A/E 集成的接入点：把真实孪生状态转成可喂给 RuntimeBridge 的载荷
    # ------------------------------------------------------------------
    def to_runtime_payload(self) -> dict[str, Any]:
        """导出"真实仿真模式"状态载荷，作为替换 E 的过渡适配器的平滑接入点。

        E 的 ``RuntimeBridge`` 当前返回 ``data_mode="adapter_preview"``；待 B/C/D 合入后，
        A 可把对应路由改为读取本方法返回的 ``data_mode="real_simulation"`` 载荷，
        HTTP / WebSocket 契约（``SimulationStateSchema``）保持不变，无需前端改动。

        :return: 含模式标记与真实状态快照的字典。
        """
        return {
            "data_mode": "real_simulation",
            "simulation_time": round(self.env.now, 4),
            "state": self.get_state().model_dump(mode="json"),
        }

    # ------------------------------------------------------------------
    # 内部：SimPy 进程构建与物理行为
    # ------------------------------------------------------------------
    def _build_processes(self) -> None:
        """一次性构建全部 SimPy 资源与事件进程（首次 run_until 时惰性调用）。

        构建顺序：设备/人员 Resource -> 物料到货进程 -> 工序加工进程 -> 故障停机进程。
        """
        # 1) 每台设备、每名工人各建一个容量为 1 的独占资源。
        self._machine_resources = {
            m.machine_id: simpy.Resource(self.env, capacity=1) for m in self.machines
        }
        self._worker_resources = {
            w.worker_id: simpy.Resource(self.env, capacity=1) for w in self.workers
        }

        # 2) 物料到货补货进程：在各自 arrival_time 时刻把数量计入物料账本。
        for mat in self.materials:
            for arrival in mat.replenishments:
                self.env.process(self._replenish_process(mat.material_id, arrival.arrival_time, arrival.quantity))

        # 3) 工序加工进程：按计划开工时刻排序注册，模拟真实资源竞争下的执行。
        for task in sorted(self._tasks, key=lambda t: (t.start_time or 0.0, t.task_id)):
            self.env.process(self._task_process(task))

        # 4) 预登记已注入故障事件的停机进程。
        for ev in self._injected_events:
            if ev.event_type == EventType.MACHINE_FAILURE:
                p = ev.payload or {}
                self.env.process(self._late_fault_process(
                    str(p.get("machine_id", "")),
                    float(p.get("down_start", ev.event_time)),
                    float(p.get("down_end", ev.event_time + 1.0)),
                ))

        self._processes_built = True

    def _replenish_process(self, material_id: str, arrival_time: float, quantity: float):
        """物料到货 simpy 进程：等到 arrival_time 后把到货量记入账本（模拟入库）。"""
        yield self.env.timeout(max(0.0, arrival_time - self.env.now))
        self._material_ledger[material_id].append((self.env.now, quantity))

    def _task_process(self, task: TaskSchema):
        """单道工序的加工 simpy 进程。

        物理行为顺序：等待计划开工 -> 独占设备 -> 等待避开故障窗 -> 独占工人 ->
        换型等待(setup_time) -> 净加工(processing_time) -> 扣减物料 -> 释放资源。
        状态实时写入 ``_task_runtime``，供 :meth:`get_state` 读取。
        """
        rt = self._task_runtime.setdefault(
            task.task_id,
            {
                "status": TaskStatus.SCHEDULED.value,
                "machine_id": task.machine_id,
                "worker_ids": list(task.worker_ids),
                "actual_start": None,
                "actual_end": None,
            },
        )
        setup = float(task.setup_time or 0.0)
        proc = float(task.processing_time)
        # 记录原始净加工工时：故障中断后 task.processing_time 会改写为剩余工时，原值必须留档。
        rt.setdefault("original_processing_time", proc)
        # 登记本工序的 SimPy 进程句柄，故障事件据此真实 interrupt 加工进程。
        self._task_processes[task.task_id] = self.env.active_process
        start_val = float(task.start_time or 0.0)
        # 兼容两种时间口径：
        # 1) D 调度器与甘特图口径（end_time - start_time >= setup + proc）：start_time 已是含换型的总起点；
        # 2) 纯净加工起点口径（end_time - start_time == proc）：需提前 setup 分钟唤醒换型。
        if task.end_time is not None and (float(task.end_time) - start_val) >= (setup + proc - 1e-4):
            activation = max(0.0, start_val)
        else:
            activation = max(0.0, start_val - setup)
        yield self.env.timeout(max(0.0, activation - self.env.now))

        machine_id = task.machine_id or ""
        mres = self._machine_resources.get(machine_id)
        if mres is None:
            rt["status"] = TaskStatus.FAILED.value
            return

        with mres.request() as machine_req:
            yield machine_req
            # 故障窗避让：若加工区间命中设备不可用窗，整体推迟到窗口结束之后。
            yield from self._wait_out_of_fault(machine_id, setup + proc)

            # 独占本工序分配的全部工人（技能由调度阶段保证，这里只模拟占用与释放）。
            valid_workers = [w for w in task.worker_ids if w in self._worker_resources]
            worker_reqs = [self._worker_resources[w].request() for w in valid_workers]
            for req in worker_reqs:
                yield req
            try:
                rt["status"] = TaskStatus.RUNNING.value
                # 登记"该设备当前在制任务"，故障事件按设备号即可定位要打断的进程。
                self._running_task_by_machine[machine_id] = task.task_id
                if rt.get("actual_start") is None:
                    rt["actual_start"] = round(self.env.now, 4)
                # 真实执行换型等待（序列相关换型时间由调度阶段写入 setup_time）。
                if setup > 0:
                    yield self.env.timeout(setup)
                # 真实执行净加工耗时。
                yield self.env.timeout(proc)
                # 加工完成：按 BOM 定额扣减物料。
                self._consume_materials(task, self.env.now)
                rt["status"] = TaskStatus.COMPLETED.value
                rt["actual_end"] = round(self.env.now, 4)
                # 记录设备最后加工产品，供后续同类产品换型=0 的语义保持一致。
                if task.product_type:
                    self._machine_last_product[machine_id] = task.product_type
            except simpy.Interrupt:
                # 设备故障事件真实打断加工进程：置 INTERRUPTED，并按剩余工时写入待重排任务。
                if rt.get("status") != TaskStatus.INTERRUPTED.value:
                    remaining = self._remaining_processing_time(task, self.env.now)
                    self._mark_interrupted(task, remaining, self.env.now)
            finally:
                # 工序结束（含被中断）后解除设备在制占用登记并释放全部工人资源。
                if self._running_task_by_machine.get(machine_id) == task.task_id:
                    self._running_task_by_machine.pop(machine_id, None)
                for wid, req in zip(valid_workers, worker_reqs):
                    self._worker_resources[wid].release(req)

    def _wait_out_of_fault(self, machine_id: str, duration: float):
        """若任务加工区间与设备任意不可用窗重叠，则等待到该窗口结束（可能多个窗口连续）。"""
        machine = self._machine_by_id.get(machine_id)
        if machine is None:
            return
        while True:
            now = self.env.now
            overlap = next(
                (w for w in machine.unavailable_windows
                 if now < w.end_time - _EPS and now + duration > w.start_time + _EPS),
                None,
            )
            if overlap is None:
                return
            yield self.env.timeout(max(0.0, overlap.end_time - now))

    def _late_fault_process(self, machine_id: str, start: float, end: float):
        """故障停机 simpy 进程：到点后真实打断该设备上正在执行的工序，并封锁到恢复时刻。

        与旧实现"仅申请设备资源占位"不同：本进程在故障开始时刻会调用
        :meth:`_interrupt_running_task`，向正在加工的 SimPy 进程投递 ``Interrupt``
        事件，使 RUNNING 任务真正停在故障时刻并回写剩余工时（规范 §7.0）。
        """
        # 故障窗整体已过去（例如重下发方案时重放历史事件）：直接跳过，避免误伤新任务。
        if end <= self.env.now + _EPS:
            return
        yield self.env.timeout(max(0.0, start - self.env.now))
        if end <= self.env.now + _EPS:
            return
        machine = self._machine_by_id.get(machine_id)
        if machine is not None:
            machine.status = MachineStatus.DOWN
        self._interrupt_running_task(machine_id, self.env.now)
        yield self.env.timeout(max(0.0, end - self.env.now))

    # ------------------------------------------------------------------
    # 内部：故障中断与剩余工时
    # ------------------------------------------------------------------
    def _interrupt_running_task(self, machine_id: str, at: float) -> str | None:
        """真实打断某设备上正在加工的 RUNNING 任务，返回被中断的任务 ID（无则 None）。

        执行顺序：先按故障时刻结算剩余工时并写运行时账本/任务快照，再向 SimPy 进程
        投递 ``Interrupt``；加工进程在 ``except simpy.Interrupt`` 中释放设备与工人资源。
        """
        task_id = self._running_task_by_machine.get(machine_id)
        if not task_id:
            return None
        rt = self._task_runtime.get(task_id)
        if rt is None or rt.get("status") != TaskStatus.RUNNING.value:
            # 该设备已无在制任务（可能刚被同一故障窗的前一个进程打断）。
            self._running_task_by_machine.pop(machine_id, None)
            return None
        task = self._task_by_id.get(task_id)
        if task is None:
            return None
        remaining = self._remaining_processing_time(task, at)
        if remaining <= _EPS:
            # 故障时刻恰好已加工完：交给任务自身的完工事件收尾，避免重复扣料或 0 工时任务。
            return None
        self._mark_interrupted(task, remaining, at)
        process = self._task_processes.get(task_id)
        if process is not None and process.is_alive:
            process.interrupt()
        return task_id

    def _remaining_processing_time(self, task: TaskSchema, at: float) -> float:
        """按"原始净加工工时 - 已加工时长"换算剩余加工工时（不含已消耗的换型时间）。"""
        rt = self._task_runtime.get(task.task_id, {})
        original = float(rt.get("original_processing_time", task.processing_time))
        actual_start = rt.get("actual_start")
        if actual_start is None:
            return round(original, 4)
        setup = float(task.setup_time or 0.0)
        processed = max(0.0, at - float(actual_start) - setup)
        return round(max(0.0, original - processed), 4)

    def _mark_interrupted(self, task: TaskSchema, remaining: float, at: float) -> None:
        """把任务置为 INTERRUPTED，并把剩余加工工时写回快照供后续重排直接使用。

        - 运行时账本记录 ``remaining_processing_time`` / ``interrupted_at``，便于查询；
        - 任务快照的 ``processing_time`` 改写为剩余工时、``end_time`` 置空（未完工），
          重调度模块据此生成"后半段续排"任务（规范 §7.0 第 1 条）。
        """
        rt = self._task_runtime.setdefault(task.task_id, {})
        if remaining <= _EPS:
            # 边界兜底：无剩余工时则不产生 INTERRUPTED 任务，由原加工进程正常完工。
            return
        rt["status"] = TaskStatus.INTERRUPTED.value
        rt["remaining_processing_time"] = remaining
        rt["interrupted_at"] = round(at, 4)
        rt["actual_end"] = None
        task.status = TaskStatus.INTERRUPTED
        task.processing_time = remaining
        task.end_time = None
        if rt.get("actual_start") is not None:
            task.start_time = rt["actual_start"]

    def _consume_materials(self, task: TaskSchema, at_time: float) -> None:
        """按工艺路线的 BOM 定额，在工序完工时刻扣减对应物料账本。"""
        step = self._route_map.get((task.product_type, task.sequence_no))
        if step is None:
            return
        order = self._order_by_id.get(task.order_id)
        qty = order.quantity if order is not None else 1
        for req in step.material_requirements:
            if req.material_id in self._material_ledger:
                self._material_ledger[req.material_id].append(
                    (at_time, -req.quantity_per_unit * qty)
                )

    def _task_uses_material(self, task: TaskSchema, material_id: str) -> bool:
        """判断某工序是否消耗指定物料（供物料短缺事件计算影响面）。"""
        step = self._route_map.get((task.product_type, task.sequence_no))
        return step is not None and any(r.material_id == material_id for r in step.material_requirements)

    def _in_fault_window(self, machine: MachineSchema, now: float) -> bool:
        """判断设备在 now 时刻是否处于任一不可用窗内。"""
        return any(w.start_time <= now < w.end_time for w in machine.unavailable_windows)

    def _active_task_map(self, now: float) -> dict[str, TaskSchema]:
        """返回在 now 时刻正处于 RUNNING 状态的任务映射（task_id -> task）。

        优先取事件进程写入的运行时状态；尚未推进过进程时回退到计划时间区间判定，
        保证 get_state 在 run 之前也能给出合理的 BUSY/IDLE 视图。
        """
        result: dict[str, TaskSchema] = {}
        for t in self._tasks:
            rt = self._task_runtime.get(t.task_id, {})
            status = rt.get("status", TaskStatus.SCHEDULED.value)
            if status == TaskStatus.RUNNING.value:
                result[t.task_id] = t
            elif status == TaskStatus.SCHEDULED.value and t.start_time is not None and t.end_time is not None:
                if t.start_time <= now < t.end_time:
                    result[t.task_id] = t
        return result

    def _sync_runtime_resources(self) -> None:
        """把仿真运行时状态回写到资源副本的可用时间字段，供状态快照和日志读取。"""
        for m in self.machines:
            end_times = [
                rt["actual_end"]
                for t, rt in self._task_runtime.items()
                if rt.get("machine_id") == m.machine_id and rt.get("actual_end") is not None
            ]
            if end_times:
                m.available_time = max(end_times)
