"""工序 BOM 消耗与产品工艺路线公共 Schema 模块。

【调用方】`app/database/repositories/resource_repo.py`、`app/api/_runtime_bridge.py`、仿真与优化算法、`scripts/generate_data.py`。
"""

from pydantic import BaseModel, ConfigDict, Field


class MaterialRequirementSchema(BaseModel):
    """单道工序加工单件产品时的原材料定量定额（BOM 消耗项）。

    【计算公式】整道任务所需的总物料量 = `quantity_per_unit * order.quantity`。
    【给谁用】`ProcessStepSchema.material_requirements` 嵌套字段、物料齐套校验（C05）。
    """

    model_config = ConfigDict(from_attributes=True)

    # 消耗的原材料编码（如 MAT001）
    material_id: str = Field(..., min_length=1, description="物料 ID，如 MAT001")
    # 每生产 1 件成品在该工序消耗的物料数量（必须 > 0）
    quantity_per_unit: float = Field(..., gt=0.0, description="单件物料需求量")


class ProcessStepSchema(BaseModel):
    """产品标准工艺路线中的单个工序节点契约模型。

    【给谁用】`ResourceSnapshotSchema.process_routes`，决定一个订单要拆成多少个 `TaskSchema`、
    各任务的先后顺序（C03）、需要哪种技能的几个工人（C06）以及消耗什么物料（C05）。
    """

    model_config = ConfigDict(from_attributes=True)

    # 标准工序编码（如 P001）
    process_id: str = Field(..., min_length=1, description="工序 ID，如 P001")
    # 所属产品型号（如 PROD_A）
    product_type: str = Field(..., min_length=1, description="所属产品类型")
    # 在该产品全流程中的工步顺序号（从 1 开始连续递增：1 -> 2 -> 3 ...）
    sequence_no: int = Field(..., ge=1, description="工艺顺序号（从 1 递增）")
    # 工序中文名称（来自 processes 字典表）
    process_name: str = Field(..., min_length=1, description="工序名称")
    # 操作该步必需具备的人员技能标签（与 WorkerSchema.skill_types 匹配）
    required_skill: str = Field(..., min_length=1, description="所需人员技能标签")
    # 加工期间同时锁定的持证工人数量（默认至少 1 名）
    required_workers: int = Field(default=1, ge=1, description="所需人员数量")
    # 本工序消耗的原材料 BOM 定额列表
    material_requirements: list[MaterialRequirementSchema] = Field(
        default_factory=list,
        description="本工序物料消耗清单",
    )
