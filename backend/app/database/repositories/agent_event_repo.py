"""Agent 通信日志与动态扰动事件数据访问仓储（Repository）。

【模块定位】
- 管理 `agent_messages`（多智能体合同网 CFP/PROPOSE/ACCEPT 交互消息）和
  `simulation_events`（新订单插单、设备故障、物料短缺三类异常扰动事件）两张历史追踪表。
- 调用方：`app/api/_runtime_bridge.py`、`app/api/events.py`、后续成员 C 智能体模块、`tests/test_repositories_and_app.py`。
"""

import json
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.constants import EventStatus, EventType, MessageType
from app.models import AgentMessageModel, SimulationEventModel
from app.schemas import AgentMessageSchema, DisturbanceEventSchema


class AgentEventRepository:
    """Agent 消息与扰动事件仓储类。

    【给谁用】智能体协调器日志写入、异常事件注入接口、监控与协商历史前端页面。
    """

    @staticmethod
    def _to_message_schema(row: AgentMessageModel) -> AgentMessageSchema:
        """私有转换器：把消息表 ORM 行（含 `payload_json` 字符串）反序列化为 `AgentMessageSchema`。"""
        return AgentMessageSchema(
            message_id=row.message_id,
            sender=row.sender,
            receiver=row.receiver,
            message_type=MessageType(row.message_type),
            schedule_id=row.schedule_id,
            task_id=row.task_id,
            payload=json.loads(row.payload_json or "{}"),
            simulation_time=row.simulation_time,
        )

    @staticmethod
    def save_message(db: Session, message: AgentMessageSchema) -> AgentMessageSchema:
        """持久化单条 Agent 合同网通信消息（若 `message_id` 已存在则幂等更新负载与时间）。

        【调用方】单步 Agent 事件回调与单元测试。
        """
        # 步骤 1：把字典形式的 payload 序列化为非转义中文可读的 JSON 字符串
        payload_str = json.dumps(message.payload, ensure_ascii=False)
        # 步骤 2：按 message_id 查重决定 INSERT 或 UPDATE，避免重复回放报主键/唯一键冲突
        row = db.scalar(
            select(AgentMessageModel).where(AgentMessageModel.message_id == message.message_id)
        )
        if row is None:
            row = AgentMessageModel(
                message_id=message.message_id,
                sender=message.sender,
                receiver=message.receiver,
                message_type=message.message_type.value,
                schedule_id=message.schedule_id,
                task_id=message.task_id,
                payload_json=payload_str,
                simulation_time=message.simulation_time,
            )
            db.add(row)
        else:
            row.schedule_id = message.schedule_id
            row.task_id = message.task_id
            row.payload_json = payload_str
            row.simulation_time = message.simulation_time
        # 步骤 3：提交事务并回读返回标准 Schema
        db.commit()
        db.refresh(row)
        return AgentEventRepository._to_message_schema(row)

    @staticmethod
    def save_messages_bulk(db: Session, messages: list[AgentMessageSchema]) -> int:
        """批量写入一轮合同网协商产生的所有消息（全批仅执行一次 `db.commit()`）。

        【为什么需要批量方法？】
        单次全厂排程（15 个订单 ~ 60 道工序 × 每道工序 1 条 CFP + N 条 PROPOSE + 1 条 ACCEPT）
        一次会产生上百条消息；若循环调用单条 `save_message` 会触发上百次 SQLite 磁盘 fsync 耗时过长，
        使用批量方法合并在一次事务中提交，能把落库耗时压到几毫秒，保障 `<5s` 重调度指标。
        【调用方】`_runtime_bridge.run_schedule`、`_runtime_bridge.inject_event_and_reschedule`。
        """
        for msg in messages:
            payload_str = json.dumps(msg.payload, ensure_ascii=False)
            row = db.scalar(
                select(AgentMessageModel).where(AgentMessageModel.message_id == msg.message_id)
            )
            if row is None:
                db.add(
                    AgentMessageModel(
                        message_id=msg.message_id,
                        sender=msg.sender,
                        receiver=msg.receiver,
                        message_type=msg.message_type.value,
                        schedule_id=msg.schedule_id,
                        task_id=msg.task_id,
                        payload_json=payload_str,
                        simulation_time=msg.simulation_time,
                    )
                )
            else:
                row.schedule_id = msg.schedule_id
                row.task_id = msg.task_id
                row.payload_json = payload_str
                row.simulation_time = msg.simulation_time
        db.commit()
        return len(messages)

    @staticmethod
    def list_messages(
        db: Session,
        task_id: str | None = None,
        message_type: MessageType | None = None,
        limit: int = 200,
    ) -> list[AgentMessageSchema]:
        """按写入先后顺序检索 Agent 协商日志，支持按关联任务与消息类型（CFP/PROPOSE/ACCEPT 等）筛选。

        【调用方】`GET /api/v1/simulation/overview`、前端多智能体协同中心时间线。
        """
        stmt = select(AgentMessageModel).order_by(AgentMessageModel.id.asc()).limit(limit)
        if task_id is not None:
            stmt = stmt.where(AgentMessageModel.task_id == task_id)
        if message_type is not None:
            stmt = stmt.where(AgentMessageModel.message_type == message_type.value)
        rows = db.scalars(stmt).all()
        return [AgentEventRepository._to_message_schema(r) for r in rows]

    @staticmethod
    def _to_event_schema(row: SimulationEventModel) -> DisturbanceEventSchema:
        """私有转换器：把扰动事件 ORM 行反序列化为强类型 `DisturbanceEventSchema`。"""
        return DisturbanceEventSchema(
            event_id=row.event_id,
            event_type=EventType(row.event_type),
            event_time=row.event_time,
            payload=json.loads(row.payload_json or "{}"),
            status=EventStatus(row.status),
        )

    @staticmethod
    def save_event(
        db: Session,
        event: DisturbanceEventSchema,
        reschedule_seconds: float = 0.0,
    ) -> DisturbanceEventSchema:
        """保存或更新单条扰动事件记录，同时记录该事件引发重调度的真实耗时（秒）。

        【调用方】`_runtime_bridge.inject_event_and_reschedule`、单元测试。
        """
        payload_str = json.dumps(event.payload, ensure_ascii=False)
        row = db.scalar(
            select(SimulationEventModel).where(SimulationEventModel.event_id == event.event_id)
        )
        if row is None:
            row = SimulationEventModel(
                event_id=event.event_id,
                event_type=event.event_type.value,
                event_time=event.event_time,
                payload_json=payload_str,
                reschedule_seconds=reschedule_seconds,
                status=event.status.value,
            )
            db.add(row)
        else:
            row.payload_json = payload_str
            row.reschedule_seconds = reschedule_seconds
            row.status = event.status.value
        db.commit()
        db.refresh(row)
        return AgentEventRepository._to_event_schema(row)

    @staticmethod
    def update_event_result(
        db: Session,
        event_id: str,
        status: EventStatus,
        reschedule_seconds: float,
    ) -> DisturbanceEventSchema | None:
        """局部回写指定扰动事件的最终处理状态与重调度耗时（若事件不存在返回 `None`）。

        【调用方】异步重调度完成回调、单元测试。
        """
        row = db.scalar(
            select(SimulationEventModel).where(SimulationEventModel.event_id == event_id)
        )
        if row is None:
            return None
        row.status = status.value
        row.reschedule_seconds = reschedule_seconds
        db.commit()
        db.refresh(row)
        return AgentEventRepository._to_event_schema(row)

    @staticmethod
    def list_events(
        db: Session,
        event_type: EventType | None = None,
        limit: int = 100,
    ) -> list[DisturbanceEventSchema]:
        """按主键倒序（最新注入的异常在最前）查询历史扰动事件列表，支持按类型过滤。

        【调用方】`GET /api/v1/events`、前端调度控制台历史事件面板。
        """
        stmt = select(SimulationEventModel).order_by(SimulationEventModel.id.desc()).limit(limit)
        if event_type is not None:
            stmt = stmt.where(SimulationEventModel.event_type == event_type.value)
        rows = db.scalars(stmt).all()
        return [AgentEventRepository._to_event_schema(r) for r in rows]
