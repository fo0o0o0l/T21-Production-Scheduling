"""调度与数字孪生核心公共 Schema 模块：涵盖任务、C01~C10 约束违规项、评价指标、Pareto 前沿、仿真状态及重调度对比。

【模块地位】
本文件是全系统最关键的联调契约枢纽：
- 后端 `ScheduleRepository` 通过这里的 `ScheduleResultSchema`、`TaskSchema` 存取方案；
- 算法模块输出 `ScheduleResultSchema` 与 `ParetoPointSchema`；
- 仿真与 WebSocket 推送 `SimulationStateSchema`；
- 突发事件重调度返回 `RescheduleComparisonSchema` 供前端渲染 Diff 面板。
"""

from pydantic import BaseModel, ConfigDict, Field
from app.core.constants import AlgorithmType, TaskStatus
from app.schemas.common import ChangeoverRuleSchema
from app.schemas.event import DisturbanceEventSchema
from app.schemas.machine import MachineSchema
from app.schemas.material import MaterialSchema
from app.schemas.order import OrderSchema
from app.schemas.process import ProcessStepSchema
from app.schemas.worker import WorkerSchema


class TaskSchema(BaseModel):
    """单道工序生产任务（甘特图上的每一个色块对应一条 `TaskSchema`）。

    【统一时间口径（规范 §5.4，全系统唯一口径）】
    - `start_time` 是**含换型**的总起点：设备从 `start_time` 起先执行 `setup_time` 分钟换型，
      随后执行 `processing_time` 分钟净加工；
    - 因此恒有 `end_time = start_time + setup_time + processing_time`，
      设备/人员的总忙碌区间就是 `[start_time, end_time]`；
    - C01（设备无重叠）、C06（人员不冲突）、C09（故障窗禁排）必须直接使用该完整区间，
      不得再额外把 `setup_time` 前移到 `start_time` 之前，否则会漏检换型段与停机窗/相邻任务的重叠。
    """

    model_config = ConfigDict(from_attributes=True)

    # 任务全局唯一编号（全系统统一为 <order_id>-S<sequence_no>，如 O001-S1）
    task_id: str = Field(..., min_length=1, description="任务 ID，统一为 <order_id>-S<sequence_no>，如 O001-S1")
    # 所属订单 ID
    order_id: str = Field(..., min_length=1, description="所属订单 ID")
    # 所属产品型号
    product_type: str = Field(..., min_length=1, description="产品类型")
    # 标准工序编号（如 P001）
    process_id: str = Field(..., min_length=1, description="工序 ID")
    # 工艺路线顺序号（1, 2, 3...，同订单下 sequence_no=2 必须等待 1 完工后才能开工）
    sequence_no: int = Field(..., ge=1, description="工艺序号")
    # 调度器分派的执行机台编号（未排程前为 None）
    machine_id: str | None = Field(default=None, description="分配设备 ID")
    # 分派的操作工人 ID 列表
    worker_ids: list[str] = Field(default_factory=list, description="分配人员 ID 列表")
    # 上机前的序列相关换模时间（仿真分钟）
    setup_time: float = Field(default=0.0, ge=0.0, description="换型耗时（仿真分钟，计入 start_time 起始的总区间）")
    # 净加工时长（仿真分钟 = 单件工时 × 订单批量）
    processing_time: float = Field(..., gt=0.0, description="加工耗时（仿真分钟）")
    # 含换型的计划/实际开工时刻（仿真分钟，未排程为 None）
    start_time: float | None = Field(default=None, ge=0.0, description="含换型的总起点（仿真分钟）")
    # 含换型的计划/实际完工时刻（仿真分钟，未排程为 None；= start_time + setup_time + processing_time）
    end_time: float | None = Field(default=None, ge=0.0, description="完工分钟（= start_time + setup_time + processing_time）")
    # 当前任务状态（COMPLETED / RUNNING 在重调度时强制锁定，不可改动）
    status: TaskStatus = Field(default=TaskStatus.WAITING, description="任务状态")


class ConstraintViolationSchema(BaseModel):
    """单条硬约束违约明细记录（对应系统严格校核的 C01 ~ C10 十条产线硬约束）。

    【给谁用】`validate_schedule_rules`（当存在违约时记录具体任务与原因，驱动 `feasible=False` 与断言告警）。
    """

    # 约束编号（固定 C01~C10）
    rule_id: str = Field(..., description="约束编号 C01~C10")
    # 约束中文名称（如“前置工序顺序约束”“设备无重叠约束”）
    rule_name: str = Field(..., description="约束名称")
    # 触发违约的具体任务 ID（全局性错误如订单缺失时可为 None）
    task_id: str | None = Field(default=None, description="涉及任务 ID")
    # 人类可读的违约数字现场详情（含期望时间与实际违规时间）
    detail: str = Field(..., description="具体违反原因")


class ObjectiveValuesSchema(BaseModel):
    """全系统多目标优化与对比实验的统一 KPI 指标口径。

    【给谁用】调度方案评价、重调度 Diff 对比、Pareto 权衡散点、对比实验图表。
    """

    # 订单按期交付率（%）：实完工 <= due_time 的订单数占比 * 100，越大越好
    on_time_delivery_rate: float = Field(..., ge=0.0, le=100.0, description="按期交付率（%）")
    # 设备平均有效利用率（%）：全厂加工+换模总时间 / (设备总数 * makespan) * 100，越大越好
    machine_utilization: float = Field(..., ge=0.0, le=100.0, description="设备利用率（%）")
    # 全方案累计换型调整次数（整数），越小越好
    changeover_count: int = Field(..., ge=0, description="换型次数")
    # 全方案累计换型总浪费工时（仿真分钟），越小越好
    total_setup_time: float = Field(..., ge=0.0, description="累计换型时间（分钟）")
    # 最大完工时间（所有订单最晚结束的仿真分钟），越小越好
    makespan: float = Field(..., ge=0.0, description="最大完工时间（分钟）")
    # 多目标归一化综合加权评分（用于算法内部淘汰或展示综合优劣）
    weighted_score: float = Field(default=0.0, description="综合加权目标值")


class ParetoPointSchema(BaseModel):
    """NSGA-II / 多目标优化返回的 Pareto 非支配前沿单解点（权衡不同偏好的最优候选方案）。

    【交互机制】前端点击帕累托图上的某个散点后，可根据 `point_id` 直接取出其对应的 `tasks` 切换甘特图展示。
    """

    # 帕累托点编号（如 PT-01）
    point_id: str
    # 该方案对应的 KPI 指标组合
    objectives: ObjectiveValuesSchema
    # 该候选解对应的全套工序甘特排班列表
    tasks: list[TaskSchema]


class ScheduleResultSchema(BaseModel):
    """调度/重调度算法输出与持久化的统一返回信封。

    【给谁用】`/api/v1/scheduling/*` 接口、`ScheduleRepository.save_schedule`、前端调度控制台。
    """

    # 方案版本 ID（如 SCH-20261213-001）
    schedule_id: str = Field(..., min_length=1, description="调度方案 ID，如 SCH001")
    # 本次求解所采用的算法（FIFO / HEURISTIC / GA_CONTRACT_NET / NSGA2）
    algorithm: AlgorithmType = Field(..., description="使用的调度算法")
    # 方案是否在物理与工艺上可落地（等同于 violations 为空）
    feasible: bool = Field(..., description="是否全部满足硬约束")
    # 是否通过系统严格硬约束断言校验（C01~C10 全过则为 True）
    assert_passed: bool = Field(..., description="是否通过自动断言校验")
    # 本方案的多目标评价指标汇总
    objective_values: ObjectiveValuesSchema
    # 本方案排出的全部工序任务清单（含时间、设备、工人分配）
    tasks: list[TaskSchema] = Field(default_factory=list)
    # 附带的非支配 Pareto 前沿解集（方便多目标权衡切换）
    pareto_front: list[ParetoPointSchema] = Field(default_factory=list)
    # 若存在约束违约时的详细违规列表（正常合法方案为空列表 []）
    violations: list[ConstraintViolationSchema] = Field(default_factory=list)
    # 此次求解的真实墙钟耗时（单位：秒）
    runtime_seconds: float = Field(..., ge=0.0, description="算法真实墙钟耗时（秒）")


class ResourceSnapshotSchema(BaseModel):
    """某仿真时刻全厂静态+半静态产线资源完整只读快照。

    【给谁用】`ResourceRepository.load_resource_snapshot()` 一键产出，供算法调度引擎与硬约束校验器读取，
    保证整个排程过程中数据上下文自洽、不频繁读写数据库。
    """

    # 当前快照所处的仿真时钟时刻（分钟）
    current_time: float = Field(default=0.0, ge=0.0, description="当前仿真时刻（分钟）")
    # 全厂设备及其能力/窗口列表
    machines: list[MachineSchema] = Field(default_factory=list)
    # 全厂各产品工艺路线与物料 BOM
    process_routes: list[ProcessStepSchema] = Field(default_factory=list)
    # 序列相关换型规则矩阵
    changeover_rules: list[ChangeoverRuleSchema] = Field(default_factory=list)
    # 物料台账与在途补货清单
    materials: list[MaterialSchema] = Field(default_factory=list)
    # 产线人员及其技能台账
    workers: list[WorkerSchema] = Field(default_factory=list)


class SimulationConfigSchema(BaseModel):
    """数字孪生仿真环境初始化输入配置（供后续独立仿真引擎 `create_simulation` 使用）。"""

    # 固定随机种子（默认 42）
    seed: int = 42
    # 初始待生产订单集合
    orders: list[OrderSchema] = Field(default_factory=list)
    # 初始产线资源快照
    resources: ResourceSnapshotSchema = Field(default_factory=ResourceSnapshotSchema)


class SimulationStateSchema(BaseModel):
    """数字孪生仿真器实时对外广播的整线态势快照（HTTP 轮询与 WebSocket 推送均使用该结构）。"""

    # 当前推进到的仿真时钟时刻（仿真分钟）
    simulation_time: float = Field(..., ge=0.0, description="当前仿真时钟（分钟）")
    # 当前所有设备最新状态
    machines: list[MachineSchema] = Field(default_factory=list)
    # 当前所有订单进度状态
    orders: list[OrderSchema] = Field(default_factory=list)
    # 当前排程中全部任务最新执行状态
    tasks: list[TaskSchema] = Field(default_factory=list)
    # 当前推演扣减/补货后的物料库存视图
    materials: list[MaterialSchema] = Field(default_factory=list)
    # 当前人员在岗与忙闲视图
    workers: list[WorkerSchema] = Field(default_factory=list)


class RescheduleComparisonSchema(BaseModel):
    """动态扰动重调度前后完整对比报告。

    【给谁用】`POST /api/v1/events/inject` 返回体与前端 `RescheduleDiffPanel.vue`（对比指标增减与受影响任务列表）。
    """

    # 触发本次重调度的扰动事件本身（含 event_id / 类型 / 载荷 / 状态）
    event: DisturbanceEventSchema
    # 重调度之前的旧方案版本号（便于追溯旧方案甘特图）
    before_schedule_id: str
    # 重调度产生的新方案完整结果
    after_schedule: ScheduleResultSchema
    # 重调度前旧方案的指标摘要
    before_metrics: ObjectiveValuesSchema
    # 重调度后新方案的指标摘要
    after_metrics: ObjectiveValuesSchema
    # 各核心指标差值字典（after - before，正负含义由前端结合指标方向着色）
    delta_metrics: dict[str, float] = Field(
        default_factory=dict,
        description="指标变化差值（如 on_time_diff, utilization_diff, changeover_diff, makespan_diff）",
    )
    # 本次重调度中改派机台、改派人员或起止时间发生变化的任务 ID 列表（不包括已冻结任务）
    affected_task_ids: list[str] = Field(default_factory=list, description="变更或受影响任务 ID 列表")
    # 系统捕捉扰动并输出新可行方案的真实墙钟耗时（秒，目标要求 <= 5.0 秒）
    reschedule_seconds: float = Field(..., ge=0.0, description="本次重调度真实墙钟耗时（秒，目标 <= 5.0）")


class BenchmarkCaseSchema(BaseModel):
    """全组共用的标准基准算例 JSON 文件持久化模型（映射 `data/generated/benchmark_case.json`）。

    【调用方】`scripts/generate_data.py`（生成写入）、`scripts/init_database.py`（读取灌库）、`tests/`（测试夹具加载）。
    """

    # 算例名称标识
    case_name: str = "T21_BENCHMARK_CASE"
    # 生成随机种子
    seed: int = 42
    # 基准订单集（15 张基础订单）
    orders: list[OrderSchema]
    # 全量产线静态资源快照（8 设备、3 工序 12 步工艺、16 条换模、3 物料、6 工人）
    resources: ResourceSnapshotSchema
    # 预设典型三类扰动事件样例（用于一键演示与回归测试）
    sample_events: list[DisturbanceEventSchema] = Field(default_factory=list)
