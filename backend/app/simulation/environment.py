# -*- coding: utf-8 -*-
"""成员 B —— 数字孪生仿真的五个强类型公共入口（规范 §7.1）。

【分层边界】
本模块是 simulation 包对外的"门面层"，只做类型转换与调用转发：
- 只依赖 A 的公共契约（app.schemas / app.core.constants）与本包的 ProductionSimulation；
- 不导入 agents / algorithms / database / engine，符合规范"仿真不自行实现全局调度或 Agent 协议"的约束；
- 真实的 SimPy 离散事件推进封装在 production_line.py 中。

【五个入口一览】
1. create_simulation   初始化 >=8 台设备、>=3 道工序的 SimPy 仿真实例
2. apply_schedule      下发调度/重调度方案，更新待执行任务队列
3. run_simulation      推进仿真至指定分钟，返回只读状态快照
4. get_simulation_state 只读读取当前孪生状态（严禁副作用）
5. inject_simulation_event 注入三类扰动事件并识别受影响任务
"""

from __future__ import annotations

from app.schemas import (
    DisturbanceEventSchema,
    EventInjectionResultSchema,
    ScheduleResultSchema,
    SimulationConfigSchema,
    SimulationStateSchema,
)
from app.simulation.production_line import ProductionSimulation


def create_simulation(config: SimulationConfigSchema) -> ProductionSimulation:
    """初始化数字孪生仿真实例。

    依据传入的 ``SimulationConfigSchema``（订单集 + 全厂资源快照 + 随机种子）构造产线对象：
    内部会为每台设备、每名工人建立 SimPy 独占资源，并登记物料在途补货计划。
    规范要求设备 >= 8 台、工序 >= 3 道，实际数量由基准算例保证，本入口不额外伪造数据。

    :param config: 仿真初始化配置（来自 A 的基准算例或 E 的 API 请求）。
    :return: 可直接下发调度方案并推进的 ProductionSimulation 实例。
    """
    return ProductionSimulation(config)


def apply_schedule(
    simulation: ProductionSimulation,
    schedule: ScheduleResultSchema,
) -> dict:
    """把调度/重调度方案下发到 SimPy 产线，更新待执行任务队列并取消旧未开工计划。

    下发采用"整体替换"语义：新方案的任务清单会替代旧计划，内部重置事件进程，
    下一次推进时按新方案重建全部 SimPy 加工进程，从而天然实现"取消旧未开工计划"。

    :param simulation: 已创建的仿真实例。
    :param schedule: 待下发的调度方案（来自 D 的优化器或 E 的 RuntimeBridge）。
    :return: 受理回执字典，含 accepted / schedule_id / task_count / message。
    """
    task_count = simulation.apply_schedule(schedule)
    return {
        "accepted": True,
        "schedule_id": schedule.schedule_id,
        "task_count": task_count,
        "message": f"调度方案 {schedule.schedule_id} 已下发，共 {task_count} 道工序",
    }


def run_simulation(simulation: ProductionSimulation, until: float) -> SimulationStateSchema:
    """用 SimPy 把仿真推进到指定分钟，并返回该时刻的只读状态快照。

    :param simulation: 已下发过调度方案的仿真实例。
    :param until: 目标仿真分钟（必须单调递增，否则抛 ValueError）。
    :return: 推进后的 SimulationStateSchema 快照。
    """
    simulation.run_until(until=until)
    return simulation.get_state()


def get_simulation_state(simulation: ProductionSimulation) -> SimulationStateSchema:
    """只读读取当前孪生状态（设备/订单/任务/物料/人员），严禁产生任何副作用。

    本入口不会推进仿真时钟，也不会修改内部账本，可供前端高频轮询与 WebSocket 推送安全调用。

    :param simulation: 仿真实例。
    :return: 当前时刻的 SimulationStateSchema 快照。
    """
    return simulation.get_state()


def inject_simulation_event(
    simulation: ProductionSimulation,
    event: DisturbanceEventSchema,
) -> EventInjectionResultSchema:
    """向仿真环境注入三类扰动事件（插单/设备故障/物料短缺）。

    注入会真实改写资源状态（如给故障设备写入不可用窗、给物料挂账扣减、并入新订单），
    并返回受影响的工序 ID 列表，供 D 的重调度入口据此做局部滚动重排。

    :param simulation: 仿真实例。
    :param event: A/E 标准扰动事件信封。
    :return: 仿真内核的即时受理回执。
    """
    return simulation.inject_event(event)
