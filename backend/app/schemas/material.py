"""物料与在途补货计划公共 Schema。

调用方：app/database/repositories/resource_repo.py、simulation/、agents/、algorithms/。
"""

from pydantic import BaseModel, ConfigDict, Field


class MaterialArrivalSchema(BaseModel):
    """物料在途补货批次定义；给 MaterialSchema、ResourceRepository 与物料短缺重调度使用。"""

    model_config = ConfigDict(from_attributes=True)

    arrival_time: float = Field(..., ge=0.0, description="到货时间（仿真分钟）")
    quantity: float = Field(..., gt=0.0, description="到货数量")


class MaterialSchema(BaseModel):
    """物料库存与补货契约模型；给 MaterialAgent、仿真扣料、调度齐套校验与监控页使用。"""

    model_config = ConfigDict(from_attributes=True)

    material_id: str = Field(..., min_length=1, description="物料 ID，如 MAT001")
    material_name: str = Field(..., min_length=1, description="物料名称")
    stock_quantity: float = Field(..., ge=0.0, description="当前可用库存数量")
    replenishments: list[MaterialArrivalSchema] = Field(
        default_factory=list,
        description="未来计划到货/补货时间窗列表",
    )
