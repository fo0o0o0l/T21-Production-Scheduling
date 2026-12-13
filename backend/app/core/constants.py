"""项目全局统一枚举、Agent ID 约定及核心常量。

调用方：全系统各模块（schemas/、models/、repositories/、services/、simulation/、agents/、algorithms/、api/）。
"""

from enum import Enum


class MachineStatus(str, Enum):
    """设备运行状态枚举；给 MachineSchema、MachineModel、仿真与前端状态卡使用。"""

    IDLE = "IDLE"
    BUSY = "BUSY"
    DOWN = "DOWN"
    MAINTENANCE = "MAINTENANCE"


class OrderStatus(str, Enum):
    """订单生命周期状态枚举；给 OrderSchema、OrderModel、OrderService 与仿真模块使用。"""

    PENDING = "PENDING"
    SCHEDULED = "SCHEDULED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class TaskStatus(str, Enum):
    """工序生产任务状态枚举；给 TaskSchema、ProductionTaskModel、调度与重调度锁定规则使用。"""

    WAITING = "WAITING"          # 尚未排产或等待前序/资源
    SCHEDULED = "SCHEDULED"      # 已分配到调度计划，尚未到达开工时间
    READY = "READY"              # 到达开工条件等待设备就绪
    RUNNING = "RUNNING"          # 仿真中正在加工
    COMPLETED = "COMPLETED"      # 已完成（重调度时永久锁定）
    INTERRUPTED = "INTERRUPTED"  # 因设备故障等中断，需保留剩余工时重排
    FAILED = "FAILED"


class EventType(str, Enum):
    """三类动态扰动事件枚举；给 DisturbanceEventSchema、事件注入接口与重调度模块使用。"""

    NEW_ORDER = "NEW_ORDER"
    MACHINE_FAILURE = "MACHINE_FAILURE"
    MATERIAL_SHORTAGE = "MATERIAL_SHORTAGE"


class MessageType(str, Enum):
    """多 Agent 合同网通信原语枚举；给 AgentMessageSchema、AgentEventRepository 与协商页面使用。"""

    CFP = "CFP"
    PROPOSE = "PROPOSE"
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    INFORM = "INFORM"
    FAILURE = "FAILURE"


class AlgorithmType(str, Enum):
    """调度算法标识枚举；给 ScheduleResultSchema、ExperimentRecordSchema 与前端算法选择器使用。"""

    FIFO = "FIFO"
    HEURISTIC = "HEURISTIC"
    GA_CONTRACT_NET = "GA_CONTRACT_NET"
    NSGA2 = "NSGA2"


class AgentRole(str, Enum):
    """四类多 Agent 角色枚举；给 AgentStatusSchema 与前端 Agent 监控中心使用。"""

    ORDER = "ORDER"
    DEVICE = "DEVICE"
    MATERIAL = "MATERIAL"
    SCHEDULER = "SCHEDULER"


class WorkerStatus(str, Enum):
    """产线人员状态枚举；给 WorkerSchema、WorkerModel 与资源快照使用。"""

    IDLE = "IDLE"
    BUSY = "BUSY"
    OFF_DUTY = "OFF_DUTY"


class EventStatus(str, Enum):
    """扰动事件处理状态枚举；给 DisturbanceEventSchema 与 SimulationEventModel 使用。"""

    PENDING = "PENDING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"


# Agent 固定 ID 与实例化构造函数
AGENT_SCHEDULER_ID: str = "AGENT_SCHEDULER"
AGENT_MATERIAL_ID: str = "AGENT_MATERIAL"


def make_device_agent_id(machine_id: str) -> str:
    """生成实例化设备 Agent ID（如 AGENT_DEVICE_M001）；给 Agent 模块与协商日志生成调用。"""
    return f"AGENT_DEVICE_{machine_id}"


def make_order_agent_id(order_id: str) -> str:
    """生成实例化订单 Agent ID（如 AGENT_ORDER_O001）；给 Agent 模块与监控总览调用。"""
    return f"AGENT_ORDER_{order_id}"
