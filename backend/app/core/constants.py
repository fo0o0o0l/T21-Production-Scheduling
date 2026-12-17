"""项目全局统一枚举、状态机约定与 Agent ID 构造工具。

【模块定位】
- 本文件是全组 5 名成员（A~E）沟通的“公共字典”，所有涉及状态值、事件类型、算法名称的字符串必须引用这里的枚举，
  禁止在业务代码里手写魔法字符串（如 `"RUNNING"`、`"broken"`），防止前后端或模块之间拼写不一致。
- 调用方：`schemas/`、`models/`、`repositories/`、`services/`、`api/` 以及后续 B/C/D 的仿真/智能体/算法模块。

【设计技巧：为什么所有枚举都同时继承 `(str, Enum)`？】
1. 继承 `str` 后，枚举成员本身就是字符串（例如 `MachineStatus.BUSY == "BUSY"` 为 True），
   可以直接无缝写入 SQLite VARCHAR 字段，也可以被 FastAPI / Pydantic 自动序列化为 JSON 字符串给前端；
2. 继承 `Enum` 又保留了类型校验能力，Pydantic 收到非法状态字面量时会自动拦截报错。
"""

from enum import Enum


class MachineStatus(str, Enum):
    """产线物理设备运行状态枚举。

    【给谁用】`MachineSchema`、`MachineORM`、数字孪生仿真快照、前端设备卡片状态灯。
    【状态说明】
    - IDLE: 空闲待命，可立即接收下一道工序任务；
    - BUSY: 正在加工某道工序（含换模准备）；
    - DOWN: 发生突发故障停机（通常由 MACHINE_FAILURE 事件触发），在故障修复时间窗口内不可排产；
    - MAINTENANCE: 计划内预防性维护窗口（不可用于排产新任务）。
    """

    IDLE = "IDLE"
    BUSY = "BUSY"
    DOWN = "DOWN"
    MAINTENANCE = "MAINTENANCE"


class OrderStatus(str, Enum):
    """生产订单生命周期状态枚举。

    【给谁用】`OrderSchema`、`OrderORM`、`OrderService`、调度引擎与前端订单表。
    【典型流转路径】PENDING（新建待排）→ SCHEDULED（已生成调度方案）→ PROCESSING（首道工序开始执行）→ COMPLETED（末道工序完工）；
    若人工取消或未排产作废则进入 CANCELLED。
    """

    PENDING = "PENDING"
    SCHEDULED = "SCHEDULED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class TaskStatus(str, Enum):
    """单道工序任务（ScheduledTask）执行状态枚举。

    【给谁用】`TaskSchema`、`ScheduledTaskORM`、仿真推进引擎、动态重调度冻结规则。
    【高频重点 — 动态重调度冻结规则】
    当发生突发事件需要局部重调度时，并非所有工序都能推倒重来：
    - COMPLETED（已完成）与 RUNNING（正在加工）的任务在物理产线上已经发生或正在进行，重调度时**必须永久锁定**，不可改派设备或时间；
    - SCHEDULED / WAITING / READY 状态（尚未到开工时间）才允许在重调度窗口内重新分配设备和起止时间；
    - INTERRUPTED（因设备故障被迫中断）需保留未完成的剩余加工工时，重新纳入重排。
    """

    WAITING = "WAITING"          # 等待前序工序完工或等待物料/人员等前置资源就绪
    SCHEDULED = "SCHEDULED"      # 已被调度器排入甘特图（确定了机台与计划时间），尚未开工
    READY = "READY"              # 前置条件全部满足，正等待目标设备空闲即可开工
    RUNNING = "RUNNING"          # 仿真时钟进入该任务区间，设备正在实际加工中（重调度时冻结）
    COMPLETED = "COMPLETED"      # 工序已加工完成（重调度时永久冻结，不可移动）
    INTERRUPTED = "INTERRUPTED"  # 因中途设备故障等扰动被打断，后续需按剩余工时续排
    FAILED = "FAILED"            # 任务执行异常失败（如强制中止或不可恢复错误）


class EventType(str, Enum):
    """三大动态扰动事件类型枚举（对应任务书要求的三类突发异常场景）。

    【给谁用】`EventInjectRequest`、`SimulationEventORM`、事件注入接口与重调度触发器。
    """

    NEW_ORDER = "NEW_ORDER"                # 紧急插单（新增高优先级或加急交期订单，触发滚动重排）
    MACHINE_FAILURE = "MACHINE_FAILURE"    # 设备故障（指定机台在 [t, t+duration] 内 DOWN，打断或顺延受影响工序）
    MATERIAL_SHORTAGE = "MATERIAL_SHORTAGE"# 物料短缺/减损（指定物料在事件时刻发生库存扣减或补货延迟）


class MessageType(str, Enum):
    """多 Agent 合同网（Contract Net Protocol, CNP）交互原语枚举。

    【给谁用】`AgentMessageSchema`、`AgentMessageORM`、`AgentEventRepository`、前端 Agent 协商时间线。
    【合同网标准交互流程】
    1. SCHEDULER / ORDER 发出 CFP（Call For Proposals，招标公告，询问谁能承接某工序）；
    2. 各空闲 DEVICE / MATERIAL Agent 评估负荷与库存后返回 PROPOSE（投标报价：预计完工时间/换模代价）；
    3. 招标方对比标书后向中标者发 ACCEPT（中标确认），向未中标者发 REJECT（拒绝通知）；
    4. 执行完毕或中途受阻时发送 INFORM（进度汇报）或 FAILURE（故障/缺料告警）。
    """

    CFP = "CFP"
    PROPOSE = "PROPOSE"
    ACCEPT = "ACCEPT"
    REJECT = "REJECT"
    INFORM = "INFORM"
    FAILURE = "FAILURE"


class FailureType(str, Enum):
    """`FAILURE` 告警报文覆盖的故障类别枚举。

    【给谁用】`FailureAlertPayloadSchema`、Agent 故障/缺料告警报文与前端协商时间线高亮。
    【取值范围】与 `EventType` 的设备故障、物料短缺两类扰动保持一致，便于告警与事件互相追溯。
    """

    MACHINE_FAILURE = "MACHINE_FAILURE"        # 设备故障停机告警
    MATERIAL_SHORTAGE = "MATERIAL_SHORTAGE"    # 物料短缺/缺料告警


class AlgorithmType(str, Enum):
    """调度优化算法标识枚举。

    【给谁用】排程请求参数 `ScheduleRunRequest`、算法对比实验记录 `ExperimentResultORM`、前端下拉选择器。
    """

    FIFO = "FIFO"                        # 先进先出基线规则（按订单到达/编号顺序贪心派工，用于实验对比对照组）
    HEURISTIC = "HEURISTIC"              # 启发式规则调度（如 EDD 最早交期优先 / SPT 最短加工时间）
    GA_CONTRACT_NET = "GA_CONTRACT_NET"  # 遗传算法 + 多智能体合同网协同求解（本系统核心推荐算法）
    NSGA2 = "NSGA2"                      # 多目标非支配排序遗传算法（用于生成多目标 Pareto 帕累托最优解集）


class AgentRole(str, Enum):
    """产线多智能体系统的四大核心角色分类枚举。

    【给谁用】`AgentStatusSchema`、智能体监控中心角色统计、消息发送/接收方角色标识。
    """

    ORDER = "ORDER"          # 订单 Agent：代表客户订单追求最低延期与准时交付
    DEVICE = "DEVICE"        # 设备 Agent：代表具体机台追求高利用率与少换模次数
    MATERIAL = "MATERIAL"    # 物料 Agent：监控原材料库存与补货时间线，防范缺料停线
    SCHEDULER = "SCHEDULER"  # 调度协调 Agent：全局仲裁合同网竞标、协调多目标冲突并下发最终方案


class WorkerStatus(str, Enum):
    """产线操作工/技师当前状态枚举。

    【给谁用】`WorkerSchema`、`WorkerORM`、仿真人员占用状态跟踪。
    """

    IDLE = "IDLE"          # 在班空闲，可指派上岗操作对应技能等级的机台
    BUSY = "BUSY"          # 当前正在看护或操作正在运行的设备
    OFF_DUTY = "OFF_DUTY"  # 非当班时段（由班次起止时间决定）


class EventStatus(str, Enum):
    """扰动事件在系统中的处理状态枚举。

    【给谁用】`SimulationEventORM`、`EventRecordSchema`、事件注入与处理日志。
    """

    PENDING = "PENDING"      # 事件刚注入/入队，等待仿真器到达事件时刻或等待重调度响应
    PROCESSED = "PROCESSED"  # 已完成影响评估并触发重调度吸收该扰动
    FAILED = "FAILED"        # 处理该事件时发生异常（例如目标订单/设备不存在）


# =====================================================================
# 全局唯一 Agent ID 规范与构造助手
# 为什么要集中定义？防止出现某处写成 "device_M001" 而另一处写成 "DEV-M001"，
# 导致前端按 ID 关联消息与设备时对不上号。
# =====================================================================
AGENT_SCHEDULER_ID: str = "AGENT_SCHEDULER"  # 全局唯一的调度协调中心 Agent ID
AGENT_MATERIAL_ID: str = "AGENT_MATERIAL"    # 全局统一的物料管理 Agent ID


def make_device_agent_id(machine_id: str) -> str:
    """根据设备编号生成标准化的设备 Agent ID（例如 `M001` -> `AGENT_DEVICE_M001`）。

    【调用方】多智能体仿真通信日志生成模块、`_runtime_bridge.py`、后续 Agent 模块。
    """
    return f"AGENT_DEVICE_{machine_id}"


def make_order_agent_id(order_id: str) -> str:
    """根据订单编号生成标准化的订单 Agent ID（例如 `O001` -> `AGENT_ORDER_O001`）。

    【调用方】多智能体仿真通信日志生成模块、`_runtime_bridge.py`、后续 Agent 模块。
    """
    return f"AGENT_ORDER_{order_id}"
