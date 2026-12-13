"""Agent 消息与扰动事件数据仓储：记录合同网协商日志与三类扰动处理结果。

调用方：app/services/、app/api/_runtime_bridge.py、tests/test_repositories_and_app.py。
"""

import json
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.constants import EventStatus, EventType, MessageType
from app.models import AgentMessageModel, SimulationEventModel
from app.schemas import AgentMessageSchema, DisturbanceEventSchema


class AgentEventRepository:
    """持久化与检索 Agent 合同网消息及三类扰动事件。"""

    @staticmethod
    def _to_message_schema(row: AgentMessageModel) -> AgentMessageSchema:
        return AgentMessageSchema(
            message_id=row.message_id,
            sender=row.sender,
            receiver=row.receiver,
            message_type=MessageType(row.message_type),
            task_id=row.task_id,
            payload=json.loads(row.payload_json or "{}"),
            simulation_time=row.simulation_time,
        )

    @staticmethod
    def save_message(db: Session, message: AgentMessageSchema) -> AgentMessageSchema:
        """保存或更新单条 Agent 通信消息。"""
        payload_str = json.dumps(message.payload, ensure_ascii=False)
        row = db.scalar(
            select(AgentMessageModel).where(AgentMessageModel.message_id == message.message_id)
        )
        if row is None:
            row = AgentMessageModel(
                message_id=message.message_id,
                sender=message.sender,
                receiver=message.receiver,
                message_type=message.message_type.value,
                task_id=message.task_id,
                payload_json=payload_str,
                simulation_time=message.simulation_time,
            )
            db.add(row)
        else:
            row.payload_json = payload_str
            row.simulation_time = message.simulation_time
        db.commit()
        db.refresh(row)
        return AgentEventRepository._to_message_schema(row)

    @staticmethod
    def save_messages_bulk(db: Session, messages: list[AgentMessageSchema]) -> int:
        """批量保存 Agent 消息，返回写入/更新数量。"""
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
                        task_id=msg.task_id,
                        payload_json=payload_str,
                        simulation_time=msg.simulation_time,
                    )
                )
            else:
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
        """按时间顺序检索 Agent 协商日志。"""
        stmt = select(AgentMessageModel).order_by(AgentMessageModel.id.asc()).limit(limit)
        if task_id is not None:
            stmt = stmt.where(AgentMessageModel.task_id == task_id)
        if message_type is not None:
            stmt = stmt.where(AgentMessageModel.message_type == message_type.value)
        rows = db.scalars(stmt).all()
        return [AgentEventRepository._to_message_schema(r) for r in rows]

    @staticmethod
    def _to_event_schema(row: SimulationEventModel) -> DisturbanceEventSchema:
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
        """保存或更新扰动事件记录。"""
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
        """更新扰动事件处理状态与真实重调度墙钟耗时。"""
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
        """查询已注入的扰动事件历史。"""
        stmt = select(SimulationEventModel).order_by(SimulationEventModel.id.desc()).limit(limit)
        if event_type is not None:
            stmt = stmt.where(SimulationEventModel.event_type == event_type.value)
        rows = db.scalars(stmt).all()
        return [AgentEventRepository._to_event_schema(r) for r in rows]
