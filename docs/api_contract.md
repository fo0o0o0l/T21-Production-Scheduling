# T21 前后端 HTTP 与 WebSocket 接口契约

> **文档用途：** 成员 C（基础接口）、成员 E（核心接口与 Vue 前端）及成员 A（Service 编排）的唯一联调契约。  
> **数据模型源头：** 所有请求/响应字段严格与 `backend/app/schemas/` 对齐。

---

## 1. 全局通信约定

- **HTTP Base URL**：
  - 生产单端口托管模式（`一键启动.bat` / 后端直接托管 `frontend/dist`）：默认使用同源相对路径 `/api/v1`，自动适配 `127.0.0.1:8000` 与局域网 IP；
  - Vite 本地开发模式：通过 `frontend/.env.development` 中的 `VITE_API_BASE_URL` 指向 `http://127.0.0.1:8000/api/v1`。
- **WebSocket URL**：
  - 生产单端口模式：自动按当前浏览器 `protocol`（`ws:` / `wss:`）与 `host` 拼接 `/ws/simulation`；
  - Vite 开发模式：通过 `VITE_WS_URL` 指向 `ws://127.0.0.1:8000/ws/simulation`。
- **时间单位**：
  - 排程、交期、释放时间、故障窗、仿真时钟统一为 **仿真分钟（`float`）**。
  - 算法执行耗时、重调度响应耗时统一为 **真实墙钟秒（`float`）**。
- **统一响应包装（`ApiResponse`）**：

```json
{
  "code": 0,
  "message": "success",
  "data": {}
}
```

- **统一错误码表（不泄露 Python 堆栈）**：

| HTTP 状态码 | 业务 `code` | 含义 |
| :---: | :---: | :--- |
| `200` | `0` | 成功 |
| `400` | `4000` | 通用业务错误（`AppError`） |
| `404` | `4040` | 目标资源不存在（`NotFoundError`） |
| `409` | `4090` | 业务编号重复或状态冲突（`ConflictError`） |
| `422` | `4220` | 请求参数格式/字段校验失败（Pydantic） |
| `422` | `4221` | 业务规则校验失败（`BusinessValidationError`） |
| `500` | `5000` | 服务器内部错误 |

---

## 2. 系统健康检查（已内置）

### `GET /api/v1/health`
- **响应 `data`**：

```json
{
  "status": "ok",
  "database_dialect": "sqlite",
  "table_count": 15
}
```

---

## 3. 订单与资源接口（成员 C 负责路由，调用 `OrderService`）

### `GET /api/v1/orders`
- **Query 参数**：`status`（可选，`PENDING | SCHEDULED | PROCESSING | COMPLETED | CANCELLED`）
- **响应 `data`**：`OrderSchema[]`

```json
[
  {
    "order_id": "O001",
    "product_type": "A",
    "quantity": 10,
    "priority": 2,
    "release_time": 0.0,
    "due_time": 180.0,
    "status": "PENDING"
  }
]
```

### `POST /api/v1/orders`
- **请求体（`OrderCreateSchema`）**：

```json
{
  "product_type": "B",
  "quantity": 8,
  "priority": 3,
  "release_time": 20.0,
  "due_time": 160.0
}
```

> `order_id` 可省略，省略时由 `OrderService` 自动生成（如 `O016`）。

- **响应 `data`**：新建后的 `OrderSchema`。

### `GET /api/v1/orders/{order_id}`
- **响应 `data`**：`OrderSchema`（不存在时返回 HTTP `404`，`code: 4040`）。

### `PATCH /api/v1/orders/{order_id}/status`
- **请求体**：`{"status": "CANCELLED"}`
- **响应 `data`**：更新后的 `OrderSchema`。

### `DELETE /api/v1/orders/{order_id}`
- **响应 `data`**：`{"order_id": "O016", "deleted": true}`（`PROCESSING` / `COMPLETED` 状态返回 `422 / 4221`）。

### `GET /api/v1/machines`
- **响应 `data`**：`MachineSchema[]`（8+ 台设备实时状态、兼容工序、工时与故障时间窗）。

```json
[
  {
    "machine_id": "M001",
    "machine_type": "CNC",
    "process_ids": ["P001"],
    "processing_times": {"P001": 2.0},
    "status": "IDLE",
    "available_time": 0.0,
    "current_product_type": null,
    "current_task_id": null,
    "unavailable_windows": []
  }
]
```

### `GET /api/v1/resources/snapshot`
- **Query 参数**：`current_time`（可选 `float`，默认 `0.0`）
- **响应 `data`**：`ResourceSnapshotSchema`（含设备、工艺路线、换型矩阵、物料及补货计划、人员）。

---

## 4. 多 Agent 状态与协商日志接口（成员 C 负责路由）

### `GET /api/v1/agents`
- **响应 `data`**：`AgentStatusSchema[]`

```json
[
  {
    "agent_id": "AGENT_SCHEDULER",
    "role": "SCHEDULER",
    "entity_id": null,
    "status": "ACTIVE",
    "last_active_time": 15.0,
    "summary": "已完成 15 个订单合同网协商"
  }
]
```

### `GET /api/v1/agents/messages`
- **Query 参数**：`task_id`（可选）、`message_type`（可选 `CFP | PROPOSE | ACCEPT | REJECT | INFORM | FAILURE`）、`limit`（默认 `200`）
- **响应 `data`**：`AgentMessageSchema[]`

```json
[
  {
    "message_id": "MSG0001",
    "sender": "AGENT_SCHEDULER",
    "receiver": "AGENT_DEVICE_M001",
    "message_type": "CFP",
    "task_id": "T001",
    "payload": {"process_id": "P001", "quantity": 10},
    "simulation_time": 0.0
  }
]
```

---

## 5. 数字孪生仿真控制接口（成员 E 负责路由）

### `GET /api/v1/simulation/state`
- **响应 `data`**：`SimulationStateSchema`（当前 `simulation_time`、8+ 台设备、订单、任务、物料与人员实时快照）。

### `GET /api/v1/simulation/overview`
- **响应 `data`**：首屏一站式总览快照（含 `data_mode`、`running`、`state`、`resources`、`latest_schedule`、`agent_statuses`、`agent_messages`）。

### `POST /api/v1/simulation/start`
- **请求体**：`{"seed": 42, "step_minutes": 10.0}`（可选）
- **响应 `data`**：启动后的 `SimulationStateSchema`。

### `POST /api/v1/simulation/step`
- **请求体**：`{"until": 60.0}` 或 `{"delta_minutes": 15.0}`
- **响应 `data`**：推进后的 `SimulationStateSchema`。

### `POST /api/v1/simulation/stop` / `POST /api/v1/simulation/reset`
- **响应 `data`**：暂停或轻量重置仿真时钟（`t=0.0`，清除设备故障窗、保留新增订单与历史实验）后的 `SimulationStateSchema`。

### `POST /api/v1/simulation/factory-reset`
- **用途**：一键恢复出厂基准数据，清空历史排产方案、新增订单、扰动事件、智能体协商报文与实验对比结果，按外键顺序重建 15 张表初始基准数据并通过 WebSocket 广播刷新。
- **响应 `data`**：恢复后的初始 `SimulationStateSchema`。

---

## 6. 智能调度与 Pareto 前沿接口（成员 E 负责路由）

### `POST /api/v1/scheduling/run`
- **请求体**：

```json
{
  "algorithm": "GA_CONTRACT_NET",
  "seed": 42,
  "apply_to_simulation": true,
  "config": {
    "population_size": 40,
    "generations": 30
  }
}
```

- **响应 `data`**：`ScheduleResultSchema`（含 `schedule_id`、`feasible`、`assert_passed`、`objective_values`、`tasks`、`pareto_front`、`violations`、`runtime_seconds`）。

### `GET /api/v1/scheduling/{schedule_id}`
- **响应 `data`**：完整 `ScheduleResultSchema`（前端据此渲染甘特图与 10 项约束自动断言徽章）。

### `GET /api/v1/scheduling/{schedule_id}/pareto`
- **响应 `data`**：`ParetoPointSchema[]`（供前端交互式散点图点击预览不同目标权衡方案）。

---

## 7. 扰动事件注入与实时重调度对比接口（成员 E 负责路由）

### `POST /api/v1/events/inject`

> **助教提示对齐**：必须支持前端现场填写任意参数并实时计算，**严禁预计算回放**。接口直接返回完整 `RescheduleComparisonSchema`。

#### 请求体示例 1：插单（`NEW_ORDER`）
```json
{
  "event_type": "NEW_ORDER",
  "event_time": 75.0,
  "payload": {
    "order": {
      "order_id": "O016",
      "product_type": "B",
      "quantity": 10,
      "priority": 3,
      "release_time": 75.0,
      "due_time": 195.0,
      "status": "PENDING"
    }
  }
}
```

#### 请求体示例 2：设备故障（`MACHINE_FAILURE`）
```json
{
  "event_type": "MACHINE_FAILURE",
  "event_time": 90.0,
  "payload": {
    "machine_id": "M002",
    "down_start": 90.0,
    "down_end": 150.0,
    "reason": "spindle_overheat"
  }
}
```

#### 请求体示例 3：物料短缺（`MATERIAL_SHORTAGE`）
```json
{
  "event_type": "MATERIAL_SHORTAGE",
  "event_time": 105.0,
  "payload": {
    "material_id": "MAT001",
    "shortage_qty": 25.0,
    "restock_time": 145.0,
    "restock_qty": 35.0
  }
}
```

#### 响应 `data`（`RescheduleComparisonSchema`）
```json
{
  "event": {
    "event_id": "EVT001",
    "event_type": "MACHINE_FAILURE",
    "event_time": 90.0,
    "payload": {
      "machine_id": "M002",
      "down_start": 90.0,
      "down_end": 150.0,
      "reason": "spindle_overheat"
    },
    "status": "PROCESSED"
  },
  "before_schedule_id": "SCH001",
  "after_schedule": {
    "schedule_id": "SCH002",
    "algorithm": "GA_CONTRACT_NET",
    "feasible": true,
    "assert_passed": true,
    "objective_values": {
      "on_time_delivery_rate": 86.7,
      "machine_utilization": 81.2,
      "changeover_count": 4,
      "total_setup_time": 48.0,
      "makespan": 312.0,
      "weighted_score": 0.89
    },
    "tasks": [],
    "pareto_front": [],
    "violations": [],
    "runtime_seconds": 1.38
  },
  "before_metrics": {
    "on_time_delivery_rate": 93.3,
    "machine_utilization": 83.5,
    "changeover_count": 3,
    "total_setup_time": 36.0,
    "makespan": 285.0,
    "weighted_score": 0.92
  },
  "after_metrics": {
    "on_time_delivery_rate": 86.7,
    "machine_utilization": 81.2,
    "changeover_count": 4,
    "total_setup_time": 48.0,
    "makespan": 312.0,
    "weighted_score": 0.89
  },
  "delta_metrics": {
    "on_time_diff": -6.6,
    "utilization_diff": -2.3,
    "changeover_diff": 1.0,
    "makespan_diff": 27.0
  },
  "affected_task_ids": ["T005", "T008"],
  "reschedule_seconds": 1.38
}
```

---

## 8. 对比实验接口（成员 E 负责路由）

### `POST /api/v1/experiments/run`
- **请求体**：`{"experiment_ids": ["EXP001", "EXP002"], "seed": 42}`（留空则运行预设全部实验组）
- **响应 `data`**：`ExperimentRecordSchema[]`

### `GET /api/v1/experiments/results`
- **Query 参数**：`scenario`（可选）、`algorithm`（可选 `FIFO | HEURISTIC | GA_CONTRACT_NET | NSGA2`）
- **响应 `data`**：`ExperimentRecordSchema[]`

---

## 9. WebSocket 实时推送协议（`WS /ws/simulation`）

服务端主动向已连接前端推送以下 JSON 帧（前端需支持断线自动重连；后端断线捕获异常不影响仿真）：

```json
{
  "type": "state_update",
  "simulation_time": 45.0,
  "data": {}
}
```

| `type` 取值 | `data` 对应 Schema | 触发时机 |
| :--- | :--- | :--- |
| `state_update` | `SimulationStateSchema` | 仿真步进/启动/停止时 |
| `agent_message` | `AgentMessageSchema` | 合同网产生新消息时 |
| `disturbance_rescheduled` | `RescheduleComparisonSchema` | 扰动注入并完成重调度后 |
| `error` | `{"code": 4000, "message": "..."}` | 发生可控业务异常时 |

---

## 10. 前端先行开发 Mock 指引

在 B/C/D 后端核心模块尚未全部合入 `dev` 前，成员 E 可直接读取仓库内固定基准文件 `data/generated/benchmark_case.json`（与本契约结构完全一致）先行完成 Vue 5 个页面与 ECharts 甘特图、Pareto 散点图和对比面板；待后端路由就绪后，只需切换 `frontend/src/api/` 请求真实后端地址即可无缝切换，**上线验收时必须连接真实后端，禁止保留静态假数据**。
