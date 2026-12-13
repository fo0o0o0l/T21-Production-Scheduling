"""人员资源公共 Schema。

调用方：app/database/repositories/resource_repo.py、simulation/、agents/、algorithms/。
"""

from pydantic import BaseModel, ConfigDict, Field
from app.core.constants import WorkerStatus


class WorkerSchema(BaseModel):
    """产线操作工/技师资源契约模型；给 ResourceRepository、仿真与人员技能防冲突校验使用。"""

    model_config = ConfigDict(from_attributes=True)

    worker_id: str = Field(..., min_length=1, description="人员 ID，如 W001")
    worker_name: str = Field(..., min_length=1, description="人员姓名/代号")
    skill_types: list[str] = Field(default_factory=list, description="掌握技能列表")
    status: WorkerStatus = Field(default=WorkerStatus.IDLE, description="当前人员状态")
    available_time: float = Field(default=0.0, ge=0.0, description="下次最早可用仿真分钟")
