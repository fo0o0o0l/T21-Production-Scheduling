"""ORM 模型集中注册与统一导出入口（涵盖全系统 15 张关系表）。

【极其重要的高频坑 — 为什么必须在 `__init__.py` 把 15 个 ORM 类全部导入一遍？】
SQLAlchemy 的 `Base.metadata.create_all(engine)` 只会创建“在调用前已经被 Python 解释器导入并执行过类定义”的模型表！
如果某个新写的表忘了在这里 `import`，即便它继承了 `Base`，在 `init_db()` 建表时也会被悄悄跳过导致运行时报错 `no such table`！
因此通过本文件集中导入全部 15 张表，任何模块只要 `from app.models import Base`，就会自动完成 15 张表元数据的完整注册。

【调用方】`app/database/session.py`（建表）、`app/database/repositories/*.py`、`scripts/init_database.py`。
"""

from app.models.agent_message import AgentMessageModel
from app.models.base import Base, TimestampMixin
from app.models.experiment_result import ExperimentResultModel
from app.models.machine import MachineModel, MachineProcessModel
from app.models.material import MaterialArrivalModel, MaterialModel
from app.models.order import OrderModel
from app.models.process import ChangeoverRuleModel, ProcessModel, ProductRouteModel
from app.models.schedule import ProductionTaskModel, ScheduleDetailModel, SchedulePlanModel
from app.models.simulation_event import SimulationEventModel
from app.models.worker import WorkerModel

# 显式导出列表：声明本包对外提供的 2 个基础设施基类 + 15 个数据表 ORM 类
__all__ = [
    "Base",
    "TimestampMixin",
    "OrderModel",
    "MachineModel",
    "MachineProcessModel",
    "ProcessModel",
    "ProductRouteModel",
    "ChangeoverRuleModel",
    "MaterialModel",
    "MaterialArrivalModel",
    "WorkerModel",
    "ProductionTaskModel",
    "SchedulePlanModel",
    "ScheduleDetailModel",
    "AgentMessageModel",
    "SimulationEventModel",
    "ExperimentResultModel",
]
