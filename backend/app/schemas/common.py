"""跨模块通用基础 Schema（ApiResponse、TimeWindow、ChangeoverRule）。

调用方：app/main.py、app/api/*、app/database/repositories/*、app/algorithms/*。
"""

from typing import Generic, TypeVar
from pydantic import BaseModel, ConfigDict, Field, model_validator

T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    """后端统一 HTTP API 响应包装。"""

    code: int = 0
    message: str = "success"
    data: T | None = None


class TimeWindowSchema(BaseModel):
    """时间区间结构（用于表示故障、维护或计划不可用时间窗，单位：仿真分钟）。"""

    model_config = ConfigDict(from_attributes=True)

    start_time: float = Field(..., ge=0.0, description="不可用开始时间（仿真分钟）")
    end_time: float = Field(..., ge=0.0, description="不可用结束时间（仿真分钟）")
    reason: str = Field(default="FAILURE", description="原因描述")

    @model_validator(mode="after")
    def validate_window_order(self) -> "TimeWindowSchema":
        if self.end_time < self.start_time:
            raise ValueError("TimeWindowSchema.end_time 不能早于 start_time")
        return self


class ChangeoverRuleSchema(BaseModel):
    """序列相关换型时间规则（单位：仿真分钟）。"""

    model_config = ConfigDict(from_attributes=True)

    from_product: str = Field(..., min_length=1, description="切换前产品类型")
    to_product: str = Field(..., min_length=1, description="切换后产品类型")
    setup_time: float = Field(..., ge=0.0, description="换型耗时（分钟），同产品约定为 0.0")
