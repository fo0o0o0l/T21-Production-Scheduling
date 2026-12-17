"""智能排程触发、历史方案检索与 Pareto 多目标前沿业务编排服务（Service Layer）。

【模块定位】
- 本模块位于 `api/scheduling.py` 与成员 C 多智能体合同网、成员 D 调度算法引擎及 `ScheduleRepository` 之间；
- 统一封装排程求解、最新方案读取、按方案 ID 精确检索（不存在统一抛 `NotFoundError`）与 Pareto 非支配解集查询。

【调用方】`app/api/scheduling.py`、`tests/test_services_layer.py`。
"""

from __future__ import annotations

from sqlalchemy.orm import Session
from app.algorithms import assert_schedule_valid
from app.core.constants import AlgorithmType
from app.core.exceptions import NotFoundError
from app.database.repositories import OrderRepository, ResourceRepository, ScheduleRepository
from app.schemas import ParetoPointSchema, ScheduleResultSchema
from app.services.runtime_context import runtime_bridge


class SchedulingService:
    """智能调度求解、历史版本追溯与 Pareto 前沿查询编排服务类。"""

    @staticmethod
    def run_schedule(
        db: Session,
        algorithm: AlgorithmType = AlgorithmType.GA_CONTRACT_NET,
        seed: int = 42,
        apply_to_simulation: bool = True,
    ) -> ScheduleResultSchema:
        """按指定算法协同合同网与优化求解器产出可行调度方案，验证 C01~C10 断言后落库。

        【发布前门禁】委托运行时中枢求解后，在服务层返回前再次调用 `assert_schedule_valid()`
        对最终方案做独立复检；运行时中枢内部保留的 `assert_passed` 断言作为第二道门禁。

        【调用方】`POST /api/v1/scheduling/run`。
        """
        schedule = runtime_bridge.run_schedule(
            db,
            algorithm=algorithm,
            seed=seed,
            apply_to_simulation=apply_to_simulation,
        )
        resources = ResourceRepository.load_resource_snapshot(
            db, current_time=runtime_bridge.simulation_time
        )
        assert_schedule_valid(schedule, resources, OrderRepository.list_all(db))
        return schedule

    @staticmethod
    def get_latest_schedule(db: Session) -> ScheduleResultSchema | None:
        """查询系统最近一次已生效的调度方案（内存缓存优先，未命中则回退查 SQLite 历史表）。

        【调用方】`GET /api/v1/scheduling/latest`。
        """
        if runtime_bridge.latest_schedule is not None:
            return runtime_bridge.latest_schedule
        recent = ScheduleRepository.list_schedules(db, limit=1)
        return recent[0] if recent else None

    @staticmethod
    def get_schedule_detail(db: Session, schedule_id: str) -> ScheduleResultSchema:
        """按方案版本号精确读取完整调度方案与甘特明细；找不到时抛出 `NotFoundError`（HTTP 404）。

        【调用方】`GET /api/v1/scheduling/{schedule_id}`。
        """
        if runtime_bridge.latest_schedule and runtime_bridge.latest_schedule.schedule_id == schedule_id:
            return runtime_bridge.latest_schedule
        loaded = ScheduleRepository.get_schedule(db, schedule_id)
        if loaded is None:
            raise NotFoundError(f"调度方案 {schedule_id} 不存在")
        return loaded

    @staticmethod
    def get_pareto_front(db: Session, schedule_id: str) -> list[ParetoPointSchema]:
        """读取指定方案伴随产出的 Pareto 非支配权衡解集；方案不存在时抛出 `NotFoundError`。

        【调用方】`GET /api/v1/scheduling/{schedule_id}/pareto`。
        """
        if runtime_bridge.latest_schedule and runtime_bridge.latest_schedule.schedule_id == schedule_id:
            return runtime_bridge.latest_schedule.pareto_front
        points = ScheduleRepository.get_pareto_front(db, schedule_id)
        if points is None:
            raise NotFoundError(f"调度方案 {schedule_id} 不存在")
        return points
