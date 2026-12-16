# -*- coding: utf-8 -*-
"""成员 C —— 统一多智能体消息总线 MessageBus（合同网通信基座）。

【模块定位】
消息总线是四类 Agent（Order / Device / Material / Scheduler）之间唯一的通信通道，
遵循 FIPA 合同网协议（Contract Net Protocol）语义，负责：
1. 点对点投递与广播投递标准报文 ``AgentMessageSchema``；
2. 按接收方 / 消息类型 / 任务 ID 多维度留存可追溯的协商日志；
3. 提供统计量接口（总消息数、各原语计数），供前端多智能体协同中心时间线渲染。

【设计要点】
- 每个报文投递时自动分配全局自增 ``message_id``（MSG0001 递增），保证可追溯且不重复；
- 日志采用"只追加（append-only）"语义，绝不修改历史报文，确保协商过程可回放审计；
- 只依赖 A 的公共契约（schemas / constants），不触碰数据库与 SimPy 内核。

【调用方】
本包 environment.py 的五个强类型入口、negotiators.py 的各类 Agent，以及 tests/test_agents.py。
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Iterable

from app.core.constants import MessageType
from app.schemas import AgentMessageSchema

# 自动编号占位符：调用方构造报文时填入此值，表示"请总线分配全局唯一 ID"。
# 之所以不用空字符串，是因为 A 的 AgentMessageSchema.message_id 约束 min_length=1，
# 空串会在 Pydantic 构造阶段就被拦截，故采用合法的占位字面量再由 send 阶段替换。
AUTO_MESSAGE_ID = "AUTO"


class MessageBus:
    """统一消息总线：维护全局单调消息序号与可按多维检索的协商日志。"""

    def __init__(self) -> None:
        """初始化空总线：消息序号从 0 起，日志与索引均为空。"""
        self._seq = 0
        self._log: list[AgentMessageSchema] = []
        self._by_receiver: dict[str, list[AgentMessageSchema]] = defaultdict(list)
        self._by_task: dict[str, list[AgentMessageSchema]] = defaultdict(list)

    def _next_id(self) -> str:
        """生成下一个全局唯一消息 ID（MSG0001、MSG0002 ...）。"""
        self._seq += 1
        return f"MSG{self._seq:04d}"

    def send(self, message: AgentMessageSchema) -> AgentMessageSchema:
        """投递一条标准报文并登记到日志（点名接收方或广播均可）。

        为避免调用方漏填 ID，若传入报文的 ``message_id`` 为自动编号占位符 ``AUTO``，总线会分配全局唯一号；
        已带真实 ID 的报文原样保留（便于回放历史协商日志）。

        :param message: 遵循合同网协议的标准报文。
        :return: 已登记（可能已补号）的报文对象。
        """
        if message.message_id == AUTO_MESSAGE_ID:
            message = message.model_copy(update={"message_id": self._next_id()})
        else:
            # 外部自带 ID 时同步推进序号，避免后续自动编号与历史冲突
            self._seq += 1
        self._log.append(message)
        self._by_receiver[message.receiver].append(message)
        if message.task_id:
            self._by_task[message.task_id].append(message)
        return message

    def broadcast(
        self,
        sender: str,
        receivers: Iterable[str],
        message_type: MessageType,
        task_id: str | None = None,
        payload: dict | None = None,
        simulation_time: float = 0.0,
    ) -> list[AgentMessageSchema]:
        """向多个接收方批量投递同类型报文（如调度中心广播 CFP 招标）。

        :param sender: 发送方 Agent ID。
        :param receivers: 接收方 Agent ID 可迭代对象。
        :param message_type: 合同网原语类型。
        :param task_id: 关联任务 ID（广播类可为 None）。
        :param payload: 报文载荷字典。
        :param simulation_time: 发送时的仿真分钟。
        :return: 已投递的报文列表（每个接收方各一条，ID 各不相同）。
        """
        sent: list[AgentMessageSchema] = []
        for receiver in receivers:
            msg = AgentMessageSchema(
                message_id=self._next_id(),
                sender=sender,
                receiver=receiver,
                message_type=message_type,
                task_id=task_id,
                payload=dict(payload or {}),
                simulation_time=simulation_time,
            )
            sent.append(self.send(msg))
        return sent

    def messages(self) -> list[AgentMessageSchema]:
        """返回全部协商日志的浅拷贝（按投递先后排序）。"""
        return list(self._log)

    def by_receiver(self, receiver: str) -> list[AgentMessageSchema]:
        """按接收方 Agent ID 检索其收到的全部报文。"""
        return list(self._by_receiver.get(receiver, []))

    def by_task(self, task_id: str) -> list[AgentMessageSchema]:
        """按任务 ID 检索围绕该工序产生的全部协商报文。"""
        return list(self._by_task.get(task_id, []))

    def type_counts(self) -> dict[str, int]:
        """统计各合同网原语的消息数量（如 CFP/PROPOSE/ACCEPT/REJECT/INFORM）。"""
        counts = Counter(m.message_type.value for m in self._log)
        return dict(counts)

    @property
    def message_count(self) -> int:
        """总线自启动以来累计投递的报文总数。"""
        return len(self._log)

    def clear(self) -> None:
        """清空全部日志与索引（不重置消息序号，保证跨轮次 ID 单调不复用）。"""
        self._log.clear()
        self._by_receiver.clear()
        self._by_task.clear()
