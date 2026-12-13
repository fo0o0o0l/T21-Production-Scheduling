"""原材料库存与未来到货补货计划公共 Pydantic Schema 模块。

【调用方】`app/database/repositories/resource_repo.py`、`app/api/_runtime_bridge.py`、仿真与物料校验逻辑。
"""

from pydantic import BaseModel, ConfigDict, Field


class MaterialArrivalSchema(BaseModel):
    """单笔物料在途补货到货批次契约模型。

    【给谁用】`MaterialSchema.replenishments` 列表、`ResourceRepository.add_material_arrival` 入参、
    以及 C05 动态物料时间线累加逻辑（当仿真时刻到达 `arrival_time` 时，可用库存自动加上 `quantity`）。
    """

    model_config = ConfigDict(from_attributes=True)

    # 预计入库可用仿真时刻（单位：分钟）
    arrival_time: float = Field(..., ge=0.0, description="到货时间（仿真分钟）")
    # 本批次到货数量（必须严格 > 0）
    quantity: float = Field(..., gt=0.0, description="到货数量")


class MaterialSchema(BaseModel):
    """原材料台账契约模型（当前初始库存 + 未来多批次补货计划）。

    【给谁用】`ResourceSnapshotSchema.materials`、MaterialAgent 齐套检查、前端资源台账页。
    """

    model_config = ConfigDict(from_attributes=True)

    # 物料编号（如 MAT001~MAT003）
    material_id: str = Field(..., min_length=1, description="物料 ID，如 MAT001")
    # 物料中文名称
    material_name: str = Field(..., min_length=1, description="物料名称")
    # t=0 时刻库存余量（非负）
    stock_quantity: float = Field(..., ge=0.0, description="当前可用库存数量")
    # 未来按时间点分批到库的补货列表
    replenishments: list[MaterialArrivalSchema] = Field(
        default_factory=list,
        description="未来计划到货/补货时间窗列表",
    )
