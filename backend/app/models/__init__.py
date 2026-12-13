"""集中导出全部 15 张表对应的 SQLAlchemy ORM 模型，确保 metadata 完整注册。

调用方：app/database/session.py（init_db 建表前必须导入全部模型，否则 create_all 会漏表）、repositories/、scripts/init_database.py。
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
