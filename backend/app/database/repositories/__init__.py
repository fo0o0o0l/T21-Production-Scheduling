"""数据访问仓储层（Repository Layer）统一出口模块。

【设计目的】
- 将数据库 SQL / SQLAlchemy ORM 操作封装在仓储类中，向上层（Service / API / 调度引擎）
  统一输出 Pydantic 强类型 Schema（如 `OrderSchema`、`ScheduleResultSchema`），
  使上层代码彻底解耦底层到底是 SQLite 还是 MySQL，也避免 ORM Session 生命周期泄漏到接口层。
- 统一在 `__init__.py` 导出全部 5 个仓储类，方便其他模块使用
  `from app.database.repositories import OrderRepository, ResourceRepository` 一次性导入。

【调用方】`app/services/order_service.py`、`app/api/_runtime_bridge.py`、`tests/test_repositories_and_app.py`。
"""

from app.database.repositories.agent_event_repo import AgentEventRepository
from app.database.repositories.experiment_repo import ExperimentRepository
from app.database.repositories.order_repo import OrderRepository
from app.database.repositories.resource_repo import ResourceRepository
from app.database.repositories.schedule_repo import ScheduleRepository

__all__ = [
    "OrderRepository",
    "ResourceRepository",
    "ScheduleRepository",
    "AgentEventRepository",
    "ExperimentRepository",
]
