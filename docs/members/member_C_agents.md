# 成员 C —— 多智能体与合同网模块说明

> 对应分支：`feature/agents`　｜　代码目录：`backend/app/agents/`、`backend/app/api/{orders,machines,agents}.py`　｜　测试：`backend/tests/test_agents.py`

## 1. 模块定位与职责边界

实现多智能体系统的四大角色（OrderAgent / DeviceAgent / MaterialAgent / SchedulerAgent）、统一消息总线 MessageBus 与 FIPA 合同网协议（CFP→PROPOSE→ACCEPT/REJECT→INFORM），并提供订单/设备/Agent 三类基础 API 路由。

**严格边界（规范 §2）**：
- 只依赖 A 的公共契约（`app.schemas` / `app.core.constants`）；
- 全局调度通过 `optimizer_fn` 依赖注入（成员 D 的 `optimize`），本模块不实现调度算法；
- 不直接操作数据库（路由层调用 A 的 `OrderService` / `Repository`）、不修改 SimPy 内核状态。

## 2. 五个强类型公共入口（规范 §7.2）

| 入口 | 作用 |
| :--- | :--- |
| `create_agent_context(state)` | 由孪生状态实例化四类 Agent 并返回 `AgentContextSchema` |
| `send_message(message, bus)` | 投递标准报文并记录可追溯协商日志（自动编号 MSG0001...） |
| `evaluate_bid(device_agent_id, task, machine, workers)` | 设备 Agent 校验工艺/故障/人员并生成 `BidProposalSchema` 投标 |
| `check_materials(requirements, quantity, materials)` | 物料 Agent 核查库存与在途到货，返回最早齐套时间 |
| `negotiate_and_optimize(tasks, state, optimizer_fn, config)` | 组织合同网并调用优化器，返回 `(ScheduleResultSchema, 消息日志)` |

## 3. 合同网协商流程

```
SchedulerAgent --CFP 招标----> 每台兼容 DeviceAgent
DeviceAgent    --PROPOSE----> SchedulerAgent（投标报价：起止时间/换模得分）
SchedulerAgent --ACCEPT-----> 中标设备    --REJECT--> 未中标设备
SchedulerAgent --INFORM-----> 全体设备（最终方案已生成）
                     ↓
         optimizer_fn（成员 D 注入）产出全局最优方案
```

实测 3 道工序可产生 CFP/PROPOSE/ACCEPT/REJECT/INFORM 五类消息，日志可按任务、消息原语、接收方多维检索，供前端协同中心时间线渲染。

## 4. 与成员 D / E 的集成约定

- **依赖注入**：`negotiate_and_optimize` 的 `optimizer_fn` 由调用方注入。E 的 RuntimeBridge 或 A 的端到端集成脚本应传入绑定好 `orders/resources` 的适配器，例如：
  ```python
  schedule, messages = negotiate_and_optimize(
      tasks, state,
      lambda t, s, candidate_bids=None, config=None: optimize(case.orders, case.resources, config),
  )
  ```
- **API 路由**：`orders.py` / `machines.py` / `agents.py` 被 A 的 `main.py` 白名单自动挂载到 `/api/v1/*`，前端无需改动。

## 5. 输入 / 输出契约

- 输入：`SimulationStateSchema`（设备/订单/物料/人员）、`TaskSchema` 列表、`AgentMessageSchema`、`optimizer_fn`。
- 输出：`AgentContextSchema`、`BidProposalSchema`、`MaterialCheckResultSchema`、`ScheduleResultSchema` + 协商消息列表。

## 6. 独立运行命令

```bash
cd backend
pytest tests/test_agents.py -q      # 预期 5 passed
pytest tests/ -q                    # 全量回归，预期 23 passed（含 A/E 既有测试）
```

## 7. 测试覆盖

`test_agents.py` 覆盖：四类 Agent 实例化与数量一致性、消息总线自动编号与检索、设备投标、物料齐套、合同网全流程消息类型。

## 8. 已知问题与建模假设

- 设备投标的 `processing_time` 直接采用调度任务给定工时，不重复乘批量（口径与 A 的 `TaskSchema` 一致）；
- 物料齐套采用"期初库存 + 按时间到货累加"的简化时间线，不回溯历史任务占用；
- 工人技能匹配在投标阶段仅做可用性过滤，精确技能校验由 D 的 C06 约束断言兜底。

## 9. 设计报告素材

- **原理**：FIPA 合同网协议、多智能体分布式协商、BDI 角色职责划分。
- **流程图**：见第 3 节合同网时序。
- **参考文献**：
  1. Smith R. G., *The Contract Net Protocol: High-Level Communication and Control in a Distributed Problem Solver*, IEEE Trans. Computers, 1980.
  2. 范玉顺，*网络化制造系统建模与调度*，机械工业出版社。
  3. FIPA Contract Net Interaction Protocol Specification.
