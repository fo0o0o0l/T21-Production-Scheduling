"""产线操作工与技师人员资源公共 Pydantic Schema 模块。

【调用方】`app/database/repositories/resource_repo.py`、`app/api/_runtime_bridge.py`、仿真与 C06/C07 约束校验。
"""

from pydantic import BaseModel, ConfigDict, Field
from app.core.constants import WorkerStatus


class WorkerSchema(BaseModel):
    """产线人员资源契约模型（含技能清单与当前状态）。

    【核心约束关联】
    - C06（技能匹配约束）：只有 `skill_types` 包含任务 `required_skill` 的工人才能上岗操作；
    - C07（人员不重叠约束）：同一名工人在同一时刻只能服务于一台机台上的一个任务，不可分身。
    """

    model_config = ConfigDict(from_attributes=True)

    # 工人编号（如 W001~W006）
    worker_id: str = Field(..., min_length=1, description="人员 ID，如 W001")
    # 工人姓名
    worker_name: str = Field(..., min_length=1, description="人员姓名/代号")
    # 持证可操作的工序技能标签列表（如 ["CNC", "QC"]）
    skill_types: list[str] = Field(default_factory=list, description="掌握技能列表")
    # 当前出勤/忙闲状态（IDLE / BUSY / OFF_DUTY）
    status: WorkerStatus = Field(default=WorkerStatus.IDLE, description="当前人员状态")
    # 下次空闲可用的仿真时刻（分钟）
    available_time: float = Field(default=0.0, ge=0.0, description="下次最早可用仿真分钟")
