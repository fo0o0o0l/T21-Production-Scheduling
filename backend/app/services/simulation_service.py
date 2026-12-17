"""数字孪生仿真控制业务编排服务（Service Layer）。

【模块定位】
- 本模块位于 `api/simulation.py` 与底层 `RuntimeBridge` / SimPy 仿真引擎 / 仓储层之间，
  负责数字孪生仿真生命周期（状态读取、全量总览聚合、启动、步进、暂停、轻量重置、出厂基准恢复）的业务编排；
- 接口层（`api/`）仅负责 HTTP/WebSocket 请求解析与广播推送，不直接触碰底层引擎与数据库会话细节。

【调用方】`app/api/simulation.py`、`app/api/scheduling.py`、`app/api/events.py`、`tests/test_services_layer.py`。
"""

from __future__ import annotations

from typing import Any
from sqlalchemy.orm import Session
from app.database.repositories import AgentEventRepository, ResourceRepository
from app.schemas import SimulationStateSchema
from app.services.runtime_context import runtime_bridge


class SimulationService:
    """数字孪生仿真状态、控制与全景总览编排服务类（无状态静态方法集合）。"""

    @staticmethod
    def current_time() -> float:
        """读取当前内存仿真逻辑时钟（单位：仿真分钟），供 WebSocket 心跳与事件广播附加时间戳。"""
        return runtime_bridge.simulation_time

    @staticmethod
    def get_state(db: Session) -> SimulationStateSchema:
        """只读获取当前数字孪生仿真状态快照（含设备、订单、工序任务、物料与人员）。

        【调用方】`GET /api/v1/simulation/state`、`api/scheduling.py`。
        """
        return runtime_bridge.ensure_state(db)

    @staticmethod
    def get_overview(db: Session) -> dict[str, Any]:
        """聚合首屏与全局联动所需的全量运行态总览数据包。

        【聚合内容】
        - `data_mode`: 引擎运行模式标识（`"real_simulation"`）；
        - `running`: 自动推演开关标记；
        - `state` & `resources`: 产线当前实时状态与静态工艺/换型/BOM 快照；
        - `latest_schedule`: 最近一套已生效排产方案；
        - `agent_statuses` & `agent_messages`: 四类 Agent 实时状态卡片与合同网协商日志。
        【调用方】`GET /api/v1/simulation/overview`。
        """
        state = runtime_bridge.ensure_state(db)
        resources = ResourceRepository.load_resource_snapshot(db, current_time=state.simulation_time)
        db_msgs = AgentEventRepository.list_messages(db, limit=100)
        messages = db_msgs or runtime_bridge.agent_messages
        return {
            "data_mode": runtime_bridge.data_mode,
            "running": runtime_bridge.running,
            "state": state.model_dump(mode="json"),
            "resources": resources.model_dump(mode="json"),
            "latest_schedule": runtime_bridge.latest_schedule.model_dump(mode="json")
            if runtime_bridge.latest_schedule
            else None,
            "agent_statuses": [a.model_dump(mode="json") for a in runtime_bridge.get_agent_statuses(db)],
            "agent_messages": [m.model_dump(mode="json") for m in messages],
        }

    @staticmethod
    def start(db: Session, step_minutes: float = 0.0) -> SimulationStateSchema:
        """启动仿真运行标志，若指定 `step_minutes > 0` 则同步推进对应分钟数。

        【调用方】`POST /api/v1/simulation/start`。
        """
        return runtime_bridge.start(db, step_minutes=step_minutes)

    @staticmethod
    def step(
        db: Session,
        until: float | None = None,
        delta_minutes: float = 15.0,
    ) -> SimulationStateSchema:
        """将数字孪生逻辑时钟向前推进指定增量或推进至目标绝对时刻。

        【调用方】`POST /api/v1/simulation/step`。
        """
        return runtime_bridge.step(db, until=until, delta_minutes=delta_minutes)

    @staticmethod
    def stop(db: Session) -> SimulationStateSchema:
        """暂停仿真运行开关，保持当前仿真时钟与现场任务状态不变。

        【调用方】`POST /api/v1/simulation/stop`。
        """
        return runtime_bridge.stop(db)

    @staticmethod
    def reset(db: Session) -> SimulationStateSchema:
        """轻量重置仿真：时钟归零并清除故障窗，保留已有新建订单、排产方案与实验历史。

        【调用方】`POST /api/v1/simulation/reset`。
        """
        return runtime_bridge.reset(db)

    @staticmethod
    def factory_reset(db: Session) -> SimulationStateSchema:
        """一键恢复出厂基准数据：清空全部历史业务表记录并重建 15 订单空闲产线。

        【调用方】`POST /api/v1/simulation/factory-reset`。
        """
        return runtime_bridge.factory_reset(db)
