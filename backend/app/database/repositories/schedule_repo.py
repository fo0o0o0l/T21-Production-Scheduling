"""调度方案与生产任务数据访问仓储（Repository）：持久化调度方案主表、甘特图明细及 Pareto 前沿。

【模块定位与三表分工（答辩高频解释点）】
本仓储同时维护 `schedule_plans`、`schedule_details` 和 `production_tasks` 三张表：
1. `schedule_plans`（方案主表）：存每次求解/重调度生成的方案版本、算法名、多目标指标与 Pareto 前沿 JSON；
2. `schedule_details`（甘特明细快照表）：按 `schedule_id` 记录“该历史方案中每道任务被派到哪台机器、几分开始几分结束”，
   这样就算后面重调度覆盖了当前任务，依然可以回溯查看重调度之前的历史甘特图来做 Diff 对比；
3. `production_tasks`（当前执行任务表）：保存全产线每道工序的最新状态（如 RUNNING/COMPLETED），供仿真推进使用。

【调用方】`app/services/scheduling_service.py`（待接管）、`app/api/_runtime_bridge.py`、`tests/test_repositories_and_app.py`。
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
    """调度方案与生产任务仓储类。

    【给谁用】调度控制路由、重调度过渡引擎 `_runtime_bridge`、单元测试。
    """

    @staticmethod
    def save_schedule(db: Session, schedule: ScheduleResultSchema) -> ScheduleResultSchema:
        """在同一个数据库事务内保存调度方案主表、重建甘特明细快照并 upsert 最新生产任务状态。

        【调用方】`_runtime_bridge.run_schedule`、`_runtime_bridge.inject_event_and_reschedule`、单元测试。
        【执行步骤与防坑机制】
        - 为什么用 `db.flush()` 而不是先 `db.commit()`？
          因为 `schedule_details` 有外键指向 `schedule_plans.schedule_id`。在插入明细前调用 `flush()`
          把新方案写入 SQLite 当前事务使其获得主键可见性，但暂不提交；这样万一后续写入某条明细失败，
          整次 `save_schedule` 都可以原子回滚，不会出现“有主表无明细”的半成品脏数据！
        - 为什么明细表要“先删后插”？
          保证同一 `schedule_id` 被重复保存时幂等覆盖，不会累加重复甘特条。
        """
        # 步骤 1：把强类型多目标指标与 Pareto 前沿对象序列化成 JSON 字符串
        objective_json = schedule.objective_values.model_dump_json()
        pareto_json = json.dumps(
            [p.model_dump(mode="json") for p in schedule.pareto_front],
            ensure_ascii=False,
        )

        # 步骤 2：Upsert 方案主表 schedule_plans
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

        # 关键一步：flush 将方案主表刷入事务缓冲区，以满足子表外键约束，同时保持事务原子性
        db.flush()

        # 步骤 3：先清空该 schedule_id 下可能存在的旧明细，保证重复保存幂等
        db.execute(
            delete(ScheduleDetailModel).where(
                ScheduleDetailModel.schedule_id == schedule.schedule_id
            )
        )

        # 步骤 4：遍历任务列表，同步 upsert production_tasks，并向 schedule_details 写入历史快照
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

            # 只有已经分配了设备与起止时间的有效排程任务才进入甘特明细表（防止写入未排程空洞）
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

        # 步骤 5：整批原子提交事务，并立即通过 get_schedule 回读确认数据持久化完整
        db.commit()
        loaded = ScheduleRepository.get_schedule(db, schedule.schedule_id)
        return loaded if loaded is not None else schedule

    @staticmethod
    def _build_result_from_plan(db: Session, plan: SchedulePlanModel) -> ScheduleResultSchema:
        """私有组装器：根据方案主表 `plan` 联查其专属 `schedule_details` 与 `production_tasks` 还原完整结果。

        【关键设计点 — 为什么要优先使用 `ScheduleDetailModel` 的 machine_id / start_time / end_time？】
        因为 `production_tasks` 永远只存最新一次排程覆盖后的值，而 `schedule_details` 存的是对应 `schedule_id`
        那一版方案当时排出的机台和起止时间！优先取明细表字段，才能在查历史方案做“重调度前后对比”时不被覆盖。
        """
        # 步骤 1：按开始时间升序查询该方案的全部甘特明细
        details = db.scalars(
            select(ScheduleDetailModel)
            .where(ScheduleDetailModel.schedule_id == plan.schedule_id)
            .order_by(ScheduleDetailModel.start_time.asc(), ScheduleDetailModel.task_id.asc())
        ).all()

        # 步骤 2：批量查出关联的任务基础属性（order_id, product_type, process_id 等）建索引字典
        task_ids = [d.task_id for d in details]
        task_map: dict[str, ProductionTaskModel] = {}
        if task_ids:
            task_rows = db.scalars(
                select(ProductionTaskModel).where(ProductionTaskModel.task_id.in_(task_ids))
            ).all()
            task_map = {t.task_id: t for t in task_rows}

        # 步骤 3：逐条拼接成 TaskSchema（机台、人员、换模、起止时间全部来自历史快照明细 d）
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

        # 步骤 4：反序列化目标函数与 Pareto 点集，拼装返回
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
        """按 `schedule_id` 查询单套调度方案完整详情（含甘特任务列表与 Pareto 前沿）。

        【调用方】`GET /api/v1/scheduling/{schedule_id}`、本类 `save_schedule` 提交后回读。
        """
        plan = db.scalar(
            select(SchedulePlanModel).where(SchedulePlanModel.schedule_id == schedule_id)
        )
        if plan is None:
            return None
        return ScheduleRepository._build_result_from_plan(db, plan)

    @staticmethod
    def list_schedules(db: Session, limit: int = 20) -> list[ScheduleResultSchema]:
        """按自增主键倒序（最新排程在最前）查询历史调度方案列表。

        【调用方】`GET /api/v1/scheduling/latest`、`GET /api/v1/scheduling/history`。
        """
        plans = db.scalars(
            select(SchedulePlanModel)
            .order_by(SchedulePlanModel.id.desc())
            .limit(limit)
        ).all()
        return [ScheduleRepository._build_result_from_plan(db, p) for p in plans]

    @staticmethod
    def get_pareto_front(db: Session, schedule_id: str) -> list[ParetoPointSchema] | None:
        """单独读取指定调度方案附带的 Pareto 非支配解集（多目标权衡散点数据）。

        【调用方】`GET /api/v1/scheduling/{schedule_id}/pareto` 路由。
        """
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
        """查询当前 `production_tasks` 生产任务执行表，支持按订单编号或任务状态过滤。

        【调用方】`_runtime_bridge.ensure_state`（冷启动恢复任务状态）、产线进度检查、单元测试。
        """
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
