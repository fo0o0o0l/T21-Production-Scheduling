"""产线资源数据仓储：读取与更新设备、工艺路线、换型规则、物料及人员。

调用方：app/services/order_service.py、app/api/_runtime_bridge.py、tests/test_repositories_and_app.py。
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

# 哨兵对象：用于区分“调用方未传该参数（保持原值）”与“显式传入 None（清空字段）”
_UNSET: Any = object()


class ResourceRepository:
    """产线静态配置与动态资源仓储类；给 OrderService、仿真/调度过渡适配器与未来业务 Service 使用。"""

    @staticmethod
    def _to_machine_schema(
        row: MachineModel,
        capabilities: list[MachineProcessModel],
    ) -> MachineSchema:
        """把设备 ORM 行与工序工时映射组装为强类型 MachineSchema；仅供本类内部调用。"""
        windows_raw = json.loads(row.unavailable_windows_json or "[]")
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
        """联查 machines 与 machine_processes 返回全量设备能力；给 OrderService 与 load_resource_snapshot 调用。"""
        machines = db.scalars(select(MachineModel).order_by(MachineModel.machine_id.asc())).all()
        caps = db.scalars(
            select(MachineProcessModel).order_by(
                MachineProcessModel.machine_id.asc(),
                MachineProcessModel.process_id.asc(),
            )
        ).all()
        cap_map: dict[str, list[MachineProcessModel]] = {}
        for cap in caps:
            cap_map.setdefault(cap.machine_id, []).append(cap)

        return [
            ResourceRepository._to_machine_schema(m, cap_map.get(m.machine_id, []))
            for m in machines
        ]

    @staticmethod
    def get_machine(db: Session, machine_id: str) -> MachineSchema | None:
        """按设备 ID 查询单台设备详情（含兼容工序与故障窗）；给本类 update_machine_state 调用。"""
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
        """局部更新设备状态或故障窗（_UNSET 参数保持原值，None 可清空）；给故障事件注入与测试调用。"""
        row = db.scalar(select(MachineModel).where(MachineModel.machine_id == machine_id))
        if row is None:
            return None

        if status is not None:
            row.status = status.value
        if available_time is not None:
            row.available_time = available_time
        if current_product_type is not _UNSET:
            row.current_product_type = current_product_type
        if current_task_id is not _UNSET:
            row.current_task_id = current_task_id
        if unavailable_windows is not None:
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
        """联查工序名称与工艺路线（含物料 BOM）；给 OrderService.create_order 校验产品与 load_resource_snapshot 调用。"""
        proc_names = {
            p.process_id: p.process_name
            for p in db.scalars(select(ProcessModel)).all()
        }
        stmt = select(ProductRouteModel).order_by(
            ProductRouteModel.product_type.asc(),
            ProductRouteModel.sequence_no.asc(),
        )
        if product_type is not None:
            stmt = stmt.where(ProductRouteModel.product_type == product_type)

        routes = db.scalars(stmt).all()
        result: list[ProcessStepSchema] = []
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
        """查询全部序列相关换型规则；给 load_resource_snapshot 调用。"""
        rows = db.scalars(
            select(ChangeoverRuleModel).order_by(
                ChangeoverRuleModel.from_product.asc(),
                ChangeoverRuleModel.to_product.asc(),
            )
        ).all()
        return [ChangeoverRuleSchema.model_validate(r) for r in rows]

    @staticmethod
    def list_materials(db: Session) -> list[MaterialSchema]:
        """联查物料库存与按到达时间排序的在途补货计划；给 load_resource_snapshot 与本类补货更新调用。"""
        materials = db.scalars(
            select(MaterialModel).order_by(MaterialModel.material_id.asc())
        ).all()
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
        """更新指定物料当前库存（下限钳位为 0.0 防负库存）；给仓储测试与库存同步调用。"""
        row = db.scalar(select(MaterialModel).where(MaterialModel.material_id == material_id))
        if row is None:
            return None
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
        """为指定物料追加一条在途补货计划；给 _runtime_bridge 处理物料短缺补货到达时调用。"""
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
        """查询全部产线人员及其技能标签列表；给 load_resource_snapshot 调用。"""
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
        """聚合 7 张资源表构建完整只读资源快照；给 OrderService、仿真初始化、调度算法与测试一键调用。"""
        return ResourceSnapshotSchema(
            current_time=current_time,
            machines=ResourceRepository.list_machines(db),
            process_routes=ResourceRepository.list_process_routes(db),
            changeover_rules=ResourceRepository.list_changeover_rules(db),
            materials=ResourceRepository.list_materials(db),
            workers=ResourceRepository.list_workers(db),
        )
