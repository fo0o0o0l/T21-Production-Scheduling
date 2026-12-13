"""产线静态配置与动态资源仓储（Repository）：统一读写设备、工艺路线、换型规则、物料及人员 7 张基础表。

【模块定位】
- 在调度与仿真场景中，需要把关系型数据库里拆散的多张表（例如设备主表 + 设备工序能力映射表、物料主表 + 在途补货表）
  合并成嵌套的强类型结构（如 `MachineSchema`、`ResourceSnapshotSchema`），供优化算法与数字孪生引擎直接消费。
- 调用方：`app/services/order_service.py`（校验产品工艺）、`app/api/_runtime_bridge.py`（加载全量资源快照、记录补货/故障窗）、`tests/test_repositories_and_app.py`。
"""

import json
from typing import Any
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.constants import MachineStatus, WorkerStatus
from app.models import (
    ChangeoverRuleModel,
    MachineModel,
    MachineProcessModel,
    MaterialArrivalModel,
    MaterialModel,
    ProcessModel,
    ProductRouteModel,
    WorkerModel,
)
from app.schemas import (
    ChangeoverRuleSchema,
    MachineSchema,
    MaterialArrivalSchema,
    MaterialRequirementSchema,
    MaterialSchema,
    ProcessStepSchema,
    ResourceSnapshotSchema,
    TimeWindowSchema,
    WorkerSchema,
)

# =====================================================================
# 三态更新哨兵对象 _UNSET
# 为什么不用 None 作为默认参数？
# 因为在 update_machine_state 中，调用方传 `current_task_id=None` 表示“把设备当前任务清空（变空闲）”，
# 而不传该参数则表示“保持原数据库值不动”。使用唯一哨兵 object() 即可精准区分“未传入”与“显式清空为 None”。
# =====================================================================
_UNSET: Any = object()


class ResourceRepository:
    """产线基础资源与约束规则仓储类。

    【给谁用】`OrderService`、过渡运行适配器 `_runtime_bridge`、以及后续成员 B/C/D 的仿真/算法/资源路由。
    """

    @staticmethod
    def _to_machine_schema(
        row: MachineModel,
        capabilities: list[MachineProcessModel],
    ) -> MachineSchema:
        """私有组装器：把单行设备 ORM（`machines`）与该设备的工序能力列表（`machine_processes`）拼装为 `MachineSchema`。

        【调用方】仅限本类 `list_machines` 和 `get_machine` 内部复用，避免重复编写字段映射逻辑。
        """
        # 步骤 1：解析 JSON 字符串存储的不可用时间窗（故障/计划维护区间），空值兜底为空列表
        windows_raw = json.loads(row.unavailable_windows_json or "[]")
        # 步骤 2：把多行能力映射折叠为 process_ids 列表与 {process_id: 单件工时} 字典
        return MachineSchema(
            machine_id=row.machine_id,
            machine_type=row.machine_type,
            process_ids=[c.process_id for c in capabilities],
            processing_times={c.process_id: c.unit_processing_time for c in capabilities},
            status=MachineStatus(row.status),
            available_time=row.available_time,
            current_product_type=row.current_product_type,
            current_task_id=row.current_task_id,
            unavailable_windows=[TimeWindowSchema.model_validate(w) for w in windows_raw],
        )

    @staticmethod
    def list_machines(db: Session) -> list[MachineSchema]:
        """联查 `machines` 与 `machine_processes`，返回全部设备及每台设备可加工工序/单位工时。

        【调用方】`load_resource_snapshot`、设备监控查询与后续设备服务。
        【性能优化技巧】不使用“查 8 台设备再循环发 8 条 SQL 查能力（N+1 查询）”，而是仅用 2 条 SQL 一次查全表并在内存中按 machine_id 分组。
        """
        # 步骤 1：查询全部设备主表（按 machine_id 升序保证渲染顺序稳定）
        machines = db.scalars(select(MachineModel).order_by(MachineModel.machine_id.asc())).all()
        # 步骤 2：一次性查出全部“设备-工序能力”关系并按 machine_id 分桶映射
        caps = db.scalars(
            select(MachineProcessModel).order_by(
                MachineProcessModel.machine_id.asc(),
                MachineProcessModel.process_id.asc(),
            )
        ).all()
        cap_map: dict[str, list[MachineProcessModel]] = {}
        for cap in caps:
            cap_map.setdefault(cap.machine_id, []).append(cap)

        # 步骤 3：组装强类型列表返回
        return [
            ResourceRepository._to_machine_schema(m, cap_map.get(m.machine_id, []))
            for m in machines
        ]

    @staticmethod
    def get_machine(db: Session, machine_id: str) -> MachineSchema | None:
        """按设备 ID（如 `M001`）查询单台设备详情（含可加工工序、工时与故障时间窗）。

        【调用方】本类 `update_machine_state` 提交后回读、以及单台设备详情查询。
        """
        row = db.scalar(select(MachineModel).where(MachineModel.machine_id == machine_id))
        if row is None:
            return None
        caps = db.scalars(
            select(MachineProcessModel)
            .where(MachineProcessModel.machine_id == machine_id)
            .order_by(MachineProcessModel.process_id.asc())
        ).all()
        return ResourceRepository._to_machine_schema(row, list(caps))

    @staticmethod
    def update_machine_state(
        db: Session,
        machine_id: str,
        *,
        status: MachineStatus | None = None,
        available_time: float | None = None,
        current_product_type: Any = _UNSET,
        current_task_id: Any = _UNSET,
        unavailable_windows: list[TimeWindowSchema] | None = None,
    ) -> MachineSchema | None:
        """局部更新指定设备的运行状态、当前占用任务或故障不可用窗口。

        【调用方】设备故障事件处理、仿真设备状态同步、仓储单元测试。
        【关键参数规则】
        - `status` / `available_time` / `unavailable_windows`：传 `None` 代表不修改；
        - `current_product_type` / `current_task_id`：默认 `_UNSET` 代表不修改，显式传 `None` 代表清空（置 SQL NULL）。
        """
        row = db.scalar(select(MachineModel).where(MachineModel.machine_id == machine_id))
        if row is None:
            return None

        # 按需更新各字段：只有显式传入新值的列才会触发 UPDATE
        if status is not None:
            row.status = status.value
        if available_time is not None:
            row.available_time = available_time
        if current_product_type is not _UNSET:
            row.current_product_type = current_product_type
        if current_task_id is not _UNSET:
            row.current_task_id = current_task_id
        if unavailable_windows is not None:
            # 将 Pydantic TimeWindowSchema 列表序列化为 JSON 字符串存库
            row.unavailable_windows_json = json.dumps(
                [w.model_dump(mode="json") for w in unavailable_windows],
                ensure_ascii=False,
            )

        db.commit()
        return ResourceRepository.get_machine(db, machine_id)

    @staticmethod
    def list_process_routes(
        db: Session,
        product_type: str | None = None,
    ) -> list[ProcessStepSchema]:
        """联查工序名称字典与产品工艺路线（含物料 BOM 消耗、所需技能与人数），可选按产品型号过滤。

        【调用方】`OrderService.create_order`（校验下单的产品型号是否配置了有效工艺路线）与 `load_resource_snapshot`。
        """
        # 步骤 1：加载工序主表构建 {process_id: process_name} 中文名称字典，避免在循环内反复查表
        proc_names = {
            p.process_id: p.process_name
            for p in db.scalars(select(ProcessModel)).all()
        }
        # 步骤 2：按 product_type 与 sequence_no 顺序查出工艺步骤，确保后续直接遍历即可保证前置顺序递增
        stmt = select(ProductRouteModel).order_by(
            ProductRouteModel.product_type.asc(),
            ProductRouteModel.sequence_no.asc(),
        )
        if product_type is not None:
            stmt = stmt.where(ProductRouteModel.product_type == product_type)

        routes = db.scalars(stmt).all()
        result: list[ProcessStepSchema] = []
        # 步骤 3：把每一步存的 JSON 物料需求解析成 MaterialRequirementSchema 列表并组装输出
        for r in routes:
            reqs_raw = json.loads(r.material_reqs_json or "[]")
            result.append(
                ProcessStepSchema(
                    process_id=r.process_id,
                    product_type=r.product_type,
                    sequence_no=r.sequence_no,
                    process_name=proc_names.get(r.process_id, r.process_id),
                    required_skill=r.required_skill,
                    required_workers=r.required_workers,
                    material_requirements=[
                        MaterialRequirementSchema.model_validate(item) for item in reqs_raw
                    ],
                )
            )
        return result

    @staticmethod
    def list_changeover_rules(db: Session) -> list[ChangeoverRuleSchema]:
        """查询全部序列相关换模时间矩阵规则（同机台从 `from_product` 切换到 `to_product` 耗时）。

        【调用方】`load_resource_snapshot`，供调度解码器与约束校验器计算 C04 换模准备时间。
        """
        rows = db.scalars(
            select(ChangeoverRuleModel).order_by(
                ChangeoverRuleModel.from_product.asc(),
                ChangeoverRuleModel.to_product.asc(),
            )
        ).all()
        return [ChangeoverRuleSchema.model_validate(r) for r in rows]

    @staticmethod
    def list_materials(db: Session) -> list[MaterialSchema]:
        """联查物料当前库存（`materials`）与按到达时刻升序排列的在途补货计划（`material_arrivals`）。

        【调用方】`load_resource_snapshot`、`add_material_arrival` 与物料短缺重调度逻辑。
        """
        # 步骤 1：查全部物料主记录
        materials = db.scalars(
            select(MaterialModel).order_by(MaterialModel.material_id.asc())
        ).all()
        # 步骤 2：一次查出全部补货记录（注意按 arrival_time 升序排好，方便调度器直接按时间轴累加入库）
        arrivals = db.scalars(
            select(MaterialArrivalModel).order_by(
                MaterialArrivalModel.material_id.asc(),
                MaterialArrivalModel.arrival_time.asc(),
            )
        ).all()
        arr_map: dict[str, list[MaterialArrivalSchema]] = {}
        for arr in arrivals:
            arr_map.setdefault(arr.material_id, []).append(
                MaterialArrivalSchema(arrival_time=arr.arrival_time, quantity=arr.quantity)
            )

        # 步骤 3：组装含在途补货清单的 MaterialSchema
        return [
            MaterialSchema(
                material_id=m.material_id,
                material_name=m.material_name,
                stock_quantity=m.stock_quantity,
                replenishments=arr_map.get(m.material_id, []),
            )
            for m in materials
        ]

    @staticmethod
    def update_material_stock(
        db: Session,
        material_id: str,
        stock_quantity: float,
    ) -> MaterialSchema | None:
        """更新指定物料的库存总量（强制不低于 0.0 防止写入负库存），若物料不存在返回 `None`。

        【调用方】仓储单元测试、物料台账人工校准接口。
        """
        row = db.scalar(select(MaterialModel).where(MaterialModel.material_id == material_id))
        if row is None:
            return None
        # 下限钳位为 0.0，避免外部传入负值破坏 C05 物料守恒前提
        row.stock_quantity = max(0.0, stock_quantity)
        db.commit()
        arrivals = db.scalars(
            select(MaterialArrivalModel)
            .where(MaterialArrivalModel.material_id == material_id)
            .order_by(MaterialArrivalModel.arrival_time.asc())
        ).all()
        return MaterialSchema(
            material_id=row.material_id,
            material_name=row.material_name,
            stock_quantity=row.stock_quantity,
            replenishments=[
                MaterialArrivalSchema(arrival_time=a.arrival_time, quantity=a.quantity)
                for a in arrivals
            ],
        )

    @staticmethod
    def add_material_arrival(
        db: Session,
        material_id: str,
        arrival: MaterialArrivalSchema,
    ) -> MaterialSchema | None:
        """为指定物料追加一条未来时刻的在途补货到货记录。

        【调用方】`_runtime_bridge.inject_event_and_reschedule`（当注入 `MATERIAL_SHORTAGE` 且附带紧急补货时刻/数量时落库）、测试。
        """
        row = db.scalar(select(MaterialModel).where(MaterialModel.material_id == material_id))
        if row is None:
            return None
        db.add(
            MaterialArrivalModel(
                material_id=material_id,
                arrival_time=arrival.arrival_time,
                quantity=arrival.quantity,
            )
        )
        db.commit()
        return next(
            (m for m in ResourceRepository.list_materials(db) if m.material_id == material_id),
            None,
        )

    @staticmethod
    def list_workers(db: Session) -> list[WorkerSchema]:
        """查询全部产线操作工人及其持证技能集合、当前在岗状态与可用时刻。

        【调用方】`load_resource_snapshot`，用于校验或指派符合 C06 技能要求的人员。
        """
        rows = db.scalars(select(WorkerModel).order_by(WorkerModel.worker_id.asc())).all()
        return [
            WorkerSchema(
                worker_id=w.worker_id,
                worker_name=w.worker_name,
                skill_types=json.loads(w.skill_types_json or "[]"),
                status=WorkerStatus(w.status),
                available_time=w.available_time,
            )
            for w in rows
        ]

    @staticmethod
    def load_resource_snapshot(db: Session, current_time: float = 0.0) -> ResourceSnapshotSchema:
        """一键聚合全部 7 张静态/半静态产线资源表，生成指定仿真时刻的完整只读资源快照。

        【调用方】
        - `OrderService`（创建订单时检查工艺路线）；
        - `_runtime_bridge.ensure_state`（启动时一次性把真实 SQLite 产线数据装入内存仿真上下文）；
        - 后续成员 B/C/D 的仿真环境初始化与遗传算法求解器。
        """
        return ResourceSnapshotSchema(
            current_time=current_time,
            machines=ResourceRepository.list_machines(db),
            process_routes=ResourceRepository.list_process_routes(db),
            changeover_rules=ResourceRepository.list_changeover_rules(db),
            materials=ResourceRepository.list_materials(db),
            workers=ResourceRepository.list_workers(db),
        )
