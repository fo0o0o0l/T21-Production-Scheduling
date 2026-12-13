"""调度方案与任务数据仓储：持久化调度主表、甘特明细及 Pareto 前沿。

调用方：app/services/scheduling_service.py、app/api/_runtime_bridge.py、tests/test_repositories_and_app.py。
"""

import json
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from app.core.constants import AlgorithmType, TaskStatus
from app.models import ProductionTaskModel, ScheduleDetailModel, SchedulePlanModel
from app.schemas import (
    ObjectiveValuesSchema,
    ParetoPointSchema,
    ScheduleResultSchema,
    TaskSchema,
)


class ScheduleRepository:
    """调度方案与任务仓储类（管理 schedule_plans / schedule_details / production_tasks）；给调度接口、Service 与测试调用。"""

    @staticmethod
    def save_schedule(db: Session, schedule: ScheduleResultSchema) -> ScheduleResultSchema:
        """事务保存方案主表、替换甘特明细并同步 upsert 任务表；给 _runtime_bridge.run_schedule 与重调度调用。"""
        objective_json = schedule.objective_values.model_dump_json()
        pareto_json = json.dumps(
            [p.model_dump(mode="json") for p in schedule.pareto_front],
            ensure_ascii=False,
        )

        plan = db.scalar(
            select(SchedulePlanModel).where(SchedulePlanModel.schedule_id == schedule.schedule_id)
        )
        if plan is None:
            plan = SchedulePlanModel(
                schedule_id=schedule.schedule_id,
                algorithm_name=schedule.algorithm.value,
                feasible=schedule.feasible,
                assert_passed=schedule.assert_passed,
                objective_json=objective_json,
                pareto_front_json=pareto_json,
                runtime_seconds=schedule.runtime_seconds,
            )
            db.add(plan)
        else:
            plan.algorithm_name = schedule.algorithm.value
            plan.feasible = schedule.feasible
            plan.assert_passed = schedule.assert_passed
            plan.objective_json = objective_json
            plan.pareto_front_json = pareto_json
            plan.runtime_seconds = schedule.runtime_seconds

        db.flush()

        # 先删后插该方案的历史甘特明细，保证重复保存同一 schedule_id 时幂等且无脏数据
        db.execute(
            delete(ScheduleDetailModel).where(
                ScheduleDetailModel.schedule_id == schedule.schedule_id
            )
        )

        for task in schedule.tasks:
            worker_json = json.dumps(task.worker_ids, ensure_ascii=False)
            existing_task = db.scalar(
                select(ProductionTaskModel).where(ProductionTaskModel.task_id == task.task_id)
            )
            if existing_task is None:
                db.add(
                    ProductionTaskModel(
                        task_id=task.task_id,
                        order_id=task.order_id,
                        product_type=task.product_type,
                        process_id=task.process_id,
                        sequence_no=task.sequence_no,
                        machine_id=task.machine_id,
                        worker_ids_json=worker_json,
                        setup_time=task.setup_time,
                        processing_time=task.processing_time,
                        start_time=task.start_time,
                        end_time=task.end_time,
                        status=task.status.value,
                    )
                )
            else:
                existing_task.machine_id = task.machine_id
                existing_task.worker_ids_json = worker_json
                existing_task.setup_time = task.setup_time
                existing_task.processing_time = task.processing_time
                existing_task.start_time = task.start_time
                existing_task.end_time = task.end_time
                existing_task.status = task.status.value

            if (
                task.machine_id is not None
                and task.start_time is not None
                and task.end_time is not None
            ):
                db.add(
                    ScheduleDetailModel(
                        schedule_id=schedule.schedule_id,
                        task_id=task.task_id,
                        machine_id=task.machine_id,
                        worker_ids_json=worker_json,
                        setup_time=task.setup_time,
                        start_time=task.start_time,
                        end_time=task.end_time,
                    )
                )

        db.commit()
        loaded = ScheduleRepository.get_schedule(db, schedule.schedule_id)
        return loaded if loaded is not None else schedule

    @staticmethod
    def _build_result_from_plan(db: Session, plan: SchedulePlanModel) -> ScheduleResultSchema:
        """联查明细表与任务表还原完整 ScheduleResultSchema（保留该方案历史机台/时段）；仅供本类内部调用。"""
        details = db.scalars(
            select(ScheduleDetailModel)
            .where(ScheduleDetailModel.schedule_id == plan.schedule_id)
            .order_by(ScheduleDetailModel.start_time.asc(), ScheduleDetailModel.task_id.asc())
        ).all()

        task_ids = [d.task_id for d in details]
        task_map: dict[str, ProductionTaskModel] = {}
        if task_ids:
            task_rows = db.scalars(
                select(ProductionTaskModel).where(ProductionTaskModel.task_id.in_(task_ids))
            ).all()
            task_map = {t.task_id: t for t in task_rows}

        tasks: list[TaskSchema] = []
        for d in details:
            t = task_map.get(d.task_id)
            if t is None:
                continue
            tasks.append(
                TaskSchema(
                    task_id=d.task_id,
                    order_id=t.order_id,
                    product_type=t.product_type,
                    process_id=t.process_id,
                    sequence_no=t.sequence_no,
                    machine_id=d.machine_id,
                    worker_ids=json.loads(d.worker_ids_json or "[]"),
                    setup_time=d.setup_time,
                    processing_time=t.processing_time,
                    start_time=d.start_time,
                    end_time=d.end_time,
                    status=TaskStatus(t.status),
                )
            )

        pareto_raw = json.loads(plan.pareto_front_json or "[]")
        return ScheduleResultSchema(
            schedule_id=plan.schedule_id,
            algorithm=AlgorithmType(plan.algorithm_name),
            feasible=plan.feasible,
            assert_passed=plan.assert_passed,
            objective_values=ObjectiveValuesSchema.model_validate_json(plan.objective_json),
            tasks=tasks,
            pareto_front=[ParetoPointSchema.model_validate(p) for p in pareto_raw],
            violations=[],
            runtime_seconds=plan.runtime_seconds,
        )

    @staticmethod
    def get_schedule(db: Session, schedule_id: str) -> ScheduleResultSchema | None:
        """按方案 ID 查询完整调度方案与甘特明细；给 GET /api/v1/scheduling/{schedule_id} 与 save_schedule 调用。"""
        plan = db.scalar(
            select(SchedulePlanModel).where(SchedulePlanModel.schedule_id == schedule_id)
        )
        if plan is None:
            return None
        return ScheduleRepository._build_result_from_plan(db, plan)

    @staticmethod
    def list_schedules(db: Session, limit: int = 20) -> list[ScheduleResultSchema]:
        """按主键倒序列出最近调度方案；给 GET /api/v1/scheduling/latest 查询最新方案调用。"""
        plans = db.scalars(
            select(SchedulePlanModel)
            .order_by(SchedulePlanModel.id.desc())
            .limit(limit)
        ).all()
        return [ScheduleRepository._build_result_from_plan(db, p) for p in plans]

    @staticmethod
    def get_pareto_front(db: Session, schedule_id: str) -> list[ParetoPointSchema] | None:
        """读取指定方案保存的 Pareto 非支配点集；给 GET /api/v1/scheduling/{schedule_id}/pareto 调用。"""
        plan = db.scalar(
            select(SchedulePlanModel).where(SchedulePlanModel.schedule_id == schedule_id)
        )
        if plan is None:
            return None
        raw = json.loads(plan.pareto_front_json or "[]")
        return [ParetoPointSchema.model_validate(p) for p in raw]

    @staticmethod
    def list_tasks(
        db: Session,
        order_id: str | None = None,
        status: TaskStatus | None = None,
    ) -> list[TaskSchema]:
        """查询当前生产任务表，可选按订单/状态过滤；给 _runtime_bridge.ensure_state 加载初始任务使用。"""
        stmt = select(ProductionTaskModel).order_by(
            ProductionTaskModel.order_id.asc(),
            ProductionTaskModel.sequence_no.asc(),
        )
        if order_id is not None:
            stmt = stmt.where(ProductionTaskModel.order_id == order_id)
        if status is not None:
            stmt = stmt.where(ProductionTaskModel.status == status.value)

        rows = db.scalars(stmt).all()
        return [
            TaskSchema(
                task_id=r.task_id,
                order_id=r.order_id,
                product_type=r.product_type,
                process_id=r.process_id,
                sequence_no=r.sequence_no,
                machine_id=r.machine_id,
                worker_ids=json.loads(r.worker_ids_json or "[]"),
                setup_time=r.setup_time,
                processing_time=r.processing_time,
                start_time=r.start_time,
                end_time=r.end_time,
                status=TaskStatus(r.status),
            )
            for r in rows
        ]
