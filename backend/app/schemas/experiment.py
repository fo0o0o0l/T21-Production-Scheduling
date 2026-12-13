"""批量实验配置与结果持久化公共 Schema。

调用方：app/api/experiments.py、app/database/repositories/experiment_repo.py、experiments/。
"""

from pydantic import BaseModel, ConfigDict, Field
from app.core.constants import AlgorithmType


class ExperimentConfigSchema(BaseModel):
    """单组对比实验参数配置；给实验运行器 runner.py 配置场景与随机种子使用。"""

    experiment_id: str = Field(..., description="实验编号，如 EXP001")
    scenario: str = Field(..., description="场景分类：baseline/new_order/machine_failure/material_shortage/hybrid")
    algorithm: AlgorithmType
    seed: int = 42
    order_count: int = Field(..., gt=0)
    params: dict = Field(default_factory=dict, description="算法参数与扰动设置")


class ExperimentRecordSchema(BaseModel):
    """单组实验运行结果记录（与 summary.csv 对齐）；给 ExperimentRepository 与实验对比分析页使用。"""

    model_config = ConfigDict(from_attributes=True)

    experiment_id: str
    scenario: str
    algorithm: AlgorithmType
    seed: int
    order_count: int
    on_time_rate: float = Field(..., ge=0.0, le=100.0)
    on_time_rel_vs_fifo: float | None = Field(default=None, description="按期交付率相对 FIFO 提升（%）")
    on_time_pp_vs_fifo: float | None = Field(default=None, description="按期交付率相对 FIFO 绝对百分点差（pp）")
    machine_utilization: float = Field(..., ge=0.0, le=100.0)
    util_rel_vs_fifo: float | None = Field(default=None, description="设备利用率相对 FIFO 提升（%）")
    changeover_count: int = Field(..., ge=0)
    total_setup_time: float = Field(..., ge=0.0)
    makespan: float = Field(..., ge=0.0)
    reschedule_seconds: float = Field(default=0.0, ge=0.0)
    constraint_violations: int = Field(default=0, ge=0)
    assert_passed: bool = True
