"""跨模块通用基础 Schema 模块：定义统一响应外壳 `ApiResponse`、时间窗口 `TimeWindowSchema` 及换型规则 `ChangeoverRuleSchema`。

【调用方】`app/main.py`（健康检查与全局异常响应）、`app/api/*`、`app/database/repositories/*`、`app/algorithms/*`。
"""

from typing import Generic, TypeVar
from pydantic import BaseModel, ConfigDict, Field, model_validator

# 泛型类型变量：允许 ApiResponse[OrderSchema]、ApiResponse[list[TaskSchema]] 等强类型声明，生成精确 Swagger 文档
T = TypeVar("T")


class ApiResponse(BaseModel, Generic[T]):
    """后端统一 HTTP REST 接口响应包装外壳。

    【前后端约定（防坑核心）】
    - 无论接口成功还是报错，均返回固定的三段式 JSON：`{"code": ..., "message": ..., "data": ...}`；
    - 约定 `code == 0` 表示业务处理成功；非 0 表示错误（与前端 `src/api/http.js` 响应拦截器一一对应）；
    - 使用泛型 `Generic[T]` 后，FastAPI OpenAPI (`/docs`) 会自动把 `data` 渲染成真实的内部字段结构，方便组员联调。
    """

    # 业务状态码：0 表示成功；其余为 AppError 或系统错误码（如 4040 / 4220 / 5000）
    code: int = 0
    # 可读结果描述（成功通常为 "success" 或中文提示；失败为报错原因）
    message: str = "success"
    # 实际业务返回载荷（报错或无返回体时为 None）
    data: T | None = None


class TimeWindowSchema(BaseModel):
    """设备不可用时间区间结构（单位：仿真分钟，用于描述计划停机保养或突发故障窗口）。

    【给谁用】`MachineSchema.unavailable_windows`、设备故障注入与 C08 不可用窗避让校验。
    【配置说明】`from_attributes=True` 允许直接从字典或 ORM 属性读取并校验。
    """

    model_config = ConfigDict(from_attributes=True)

    # 不可用时段起点（仿真分钟，要求 >= 0.0）
    start_time: float = Field(..., ge=0.0, description="不可用开始时间（仿真分钟）")
    # 不可用时段终点（仿真分钟，要求 >= 0.0）
    end_time: float = Field(..., ge=0.0, description="不可用结束时间（仿真分钟）")
    # 停机原因标签（如 "MAINTENANCE" 计划维护 / "MACHINE_FAILURE" 突发故障）
    reason: str = Field(default="FAILURE", description="原因描述")

    @model_validator(mode="after")
    def validate_window_order(self) -> "TimeWindowSchema":
        """模型级后置校验：确保结束时刻不早于开始时刻。

        【为什么用 mode="after"？】单字段校验器只能看到单个字段，只有 `after` 模式才能同时比较 `start_time` 与 `end_time`，
        第一时间拦截倒挂区间（如 `[120.0, 80.0]`）以免甘特图绘制报错或死循环。
        """
        if self.end_time < self.start_time:
            raise ValueError("TimeWindowSchema.end_time 不能早于 start_time")
        return self


class ChangeoverRuleSchema(BaseModel):
    """序列相关换型准备时间规则（Sequence-Dependent Setup Time，C04 约束核心规则）。

    【业务含义】某台机台刚加工完 `from_product`，下一道紧接着切换成 `to_product` 时，
    必须先耗时 `setup_time` 分钟调整治具或清洗设备，然后才能正式开始加工。
    【调用方】`ResourceRepository.list_changeover_rules`、`ResourceSnapshotSchema`、调度求解器。
    """

    model_config = ConfigDict(from_attributes=True)

    # 切换前的上一道产品型号
    from_product: str = Field(..., min_length=1, description="切换前产品类型")
    # 切换后的下一道产品型号
    to_product: str = Field(..., min_length=1, description="切换后产品类型")
    # 换模耗时（仿真分钟，同产品连续生产约定为 0.0）
    setup_time: float = Field(..., ge=0.0, description="换型耗时（分钟），同产品约定为 0.0")
