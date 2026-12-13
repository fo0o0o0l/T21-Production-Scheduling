"""算法批量对比实验配置与结果指标公共 Pydantic Schema 模块。

【调用方】`app/api/experiments.py`、`app/database/repositories/experiment_repo.py`、`app/api/_runtime_bridge.py`、后续 `app/experiments/`。
"""

from pydantic import BaseModel, ConfigDict, Field
from app.core.constants import AlgorithmType


class ExperimentConfigSchema(BaseModel):
    """单组对比实验运行配置项（用于批处理调度实验参数注入与结果复现）。"""

    # 实验组标识（如 EXP001，一组通常会跑 FIFO 与 GA_CONTRACT_NET 各一次做配对比较）
    experiment_id: str = Field(..., description="实验编号，如 EXP001")
    # 测试扰动场景分类（baseline=正常无扰动 / new_order=插单 / machine_failure=故障 / material_shortage=缺料 / hybrid=复合扰动）
    scenario: str = Field(..., description="场景分类：baseline/new_order/machine_failure/material_shortage/hybrid")
    # 参与对比的调度算法枚举
    algorithm: AlgorithmType
    # 随机种子（如 42, 43...）
    seed: int = 42
    # 参与测试的订单规模（如 15 单）
    order_count: int = Field(..., gt=0)
    # 附加实验超参数或扰动注入参数字典
    params: dict = Field(default_factory=dict, description="算法参数与扰动设置")


class ExperimentRecordSchema(BaseModel):
    """单组单算法对比实验完整产出记录（与论文/报告汇总表 `summary.csv` 列定义严格一致）。

    【高频概念区分 — `%` 相对提升 vs `pp` 绝对百分点差】
    - `on_time_rel_vs_fifo`（相对提升%）：例如 FIFO=60%、GA=90%，则 `(90-60)/60 = +50.0%`；
    - `on_time_pp_vs_fifo`（百分点差 pp, percentage points）：`90 - 60 = +30.0 pp`。
    两者同时保存是为了让答辩报告既能讲相对降本增效比例，也能精确给出绝对百分点差异，避免歧义！
    """

    model_config = ConfigDict(from_attributes=True)

    # 实验组编号
    experiment_id: str
    # 所属扰动场景
    scenario: str
    # 本记录对应的算法类型
    algorithm: AlgorithmType
    # 实验随机数种子
    seed: int
    # 订单总数
    order_count: int
    # 按期交付率（0~100%）
    on_time_rate: float = Field(..., ge=0.0, le=100.0)
    # 按期交付率相对基线 FIFO 的相对百分比变化（FIFO 自身该项为 None）
    on_time_rel_vs_fifo: float | None = Field(default=None, description="按期交付率相对 FIFO 提升（%）")
    # 按期交付率相对基线 FIFO 的绝对百分点差（pp，FIFO 自身为 None）
    on_time_pp_vs_fifo: float | None = Field(default=None, description="按期交付率相对 FIFO 绝对百分点差（pp）")
    # 全厂设备平均利用率（0~100%）
    machine_utilization: float = Field(..., ge=0.0, le=100.0)
    # 设备利用率相对 FIFO 的提升比例（%）
    util_rel_vs_fifo: float | None = Field(default=None, description="设备利用率相对 FIFO 提升（%）")
    # 累计换模次数
    changeover_count: int = Field(..., ge=0)
    # 累计换模准备时间（仿真分钟）
    total_setup_time: float = Field(..., ge=0.0)
    # 最大完工时间 Makespan（仿真分钟）
    makespan: float = Field(..., ge=0.0)
    # 若含动态扰动，记录本次重调度墙钟响应耗时（秒）
    reschedule_seconds: float = Field(default=0.0, ge=0.0)
    # 硬约束违约条数（合法可行解必须为 0）
    constraint_violations: int = Field(default=0, ge=0)
    # 自动硬约束断言是否全部通过
    assert_passed: bool = True
