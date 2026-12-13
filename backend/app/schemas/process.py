"""工序与产品工艺路线公共 Schema。

调用方：app/database/repositories/resource_repo.py、simulation/、algorithms/、scripts/generate_data.py。
"""

from pydantic import BaseModel, ConfigDict, Field


class MaterialRequirementSchema(BaseModel):
    """单件产品某道工序对指定物料的消耗定额；给 ProcessStepSchema 与物料齐套检查使用。"""

    model_config = ConfigDict(from_attributes=True)

    material_id: str = Field(..., min_length=1, description="物料 ID，如 MAT001")
    quantity_per_unit: float = Field(..., gt=0.0, description="单件物料需求量")


class ProcessStepSchema(BaseModel):
    """产品工艺路线中的单道工序定义（含技能与物料 BOM）；给 ResourceSnapshotSchema、仿真与调度算法使用。"""

    model_config = ConfigDict(from_attributes=True)

    process_id: str = Field(..., min_length=1, description="工序 ID，如 P001")
    product_type: str = Field(..., min_length=1, description="所属产品类型")
    sequence_no: int = Field(..., ge=1, description="工艺顺序号（从 1 递增）")
    process_name: str = Field(..., min_length=1, description="工序名称")
    required_skill: str = Field(..., min_length=1, description="所需人员技能标签")
    required_workers: int = Field(default=1, ge=1, description="所需人员数量")
    material_requirements: list[MaterialRequirementSchema] = Field(
        default_factory=list,
        description="本工序物料消耗清单",
    )
