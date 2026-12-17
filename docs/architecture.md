# T21 系统总体架构与 Agent 协同设计

> **状态**：已定稿（反映 `services/` 五大编排服务补全、B/C/D 真实引擎集成与单端口托管的最终架构）

---

## 1. 总体分层架构

系统采用严格的单向分层架构：**`frontend/` → `api/` → `services/` → `(simulation/, agents/, algorithms/, experiments/, database/)`**。上层只依赖下层暴露的强类型接口与 `app/schemas/` 公共契约，杜绝反向依赖与跨层绕过。

```mermaid
flowchart TD
    UI["Vue 3 控制台 (5大视图 / ECharts 甘特图 & Pareto 图)"]
    Static["FastAPI 单端口静态托管 (GET / 与 history SPA 兜底)"]
    API["FastAPI 接口层 (app/api/: REST 路由 + WS ConnectionManager)"]
    SVC["业务编排服务层 (app/services/: 5大 Service + RuntimeBridge)"]
    SIM["成员 B: SimPy 离散事件引擎 (app/simulation/)"]
    AGT["成员 C: 多智能体合同网 (app/agents/)"]
    ALG["成员 D: GA/NSGA2、C01~C10断言与动态重调度 (app/algorithms/ & experiments/)"]
    REPO["成员 A: 数据仓储层 (app/database/repositories/)"]
    DB["SQLite 3 数据库 (data/t21_production.db, 15 张关系表)"]

    UI -->|"同源 HTTP /api/v1 & WS /ws/simulation"| API
    UI -->|"浏览器 Accept: text/html"| Static
    Static --> API
    API --> SVC
    SVC --> SIM
    SVC --> AGT
    SVC --> ALG
    SVC --> REPO
    AGT -.->|"dependency-injected optimizer_fn"| ALG
    REPO --> DB
```

---

## 2. 各层核心职责说明

1. **表现层（`frontend/src/`）**：
   - `MainLayout.vue` 维护侧边导航、实时时钟、WS 状态灯、顶部「恢复初始数据」全局重置入口；
   - `stores/systemStore.js` 集中管理孪生状态、1x/2x/5x 自动推演定时器与 WS 实时增量刷新；
   - `api/http.js` 与 `api/wsClient.js` 在单端口生产包下默认走同源相对路径，适配本机及任意局域网 IP 访问。
2. **接口传输层（`backend/app/api/` & `backend/app/main.py`）**：
   - `main.py` 按 `API_MODULE_NAMES` 白名单自动扫描挂载路由，同时托管 `frontend/dist` 静态资源，并通过 `StarletteHTTPException` 404 处理器安全提供 SPA 路由回退（严格排除 `/api/*`、`/ws/*`、`/docs`）；
   - `orders.py`、`machines.py`、`agents.py`、`simulation.py`、`scheduling.py`、`events.py`、`experiments.py` 只负责 HTTP 参数校验、调用 `services/`、包装 `ApiResponse` 与通过 `ws_manager` 广播状态帧；
   - 全局异常处理器将 `AppError`（400/404/409/4221）、Pydantic 校验错误（4220）和未捕获异常（5000）统一收敛为标准 JSON。
3. **业务编排层（`backend/app/services/`）**：
   - `OrderService`：负责订单生命周期状态机守卫、跨表工艺存在性校验及设备/资源快照读取；
   - `SimulationService`、`SchedulingService`、`EventService`、`ExperimentService`：协同底层运行时中枢 `RuntimeBridge`（[runtime_context.py](../backend/app/services/runtime_context.py)），串联“SQLite 读写 ↔ SimPy 实例同步 ↔ 多智能体协商 ↔ 算法求解与 `<5s` 重调度”。
4. **核心仿真、多智能体与优化引擎（`simulation/`、`agents/`、`algorithms/`、`experiments/`）**：
   - 三个领域模块之间互相解耦，全部基于 `app/schemas/` 与 `app/core/constants.py` 通信；
   - `RuntimeBridge` 以函数注入（`_optimizer`）把成员 D 的 `optimize` 注入成员 C 的 `negotiate_and_optimize`，完成分布式协商与全局优化的闭环。
5. **数据持久化层（`backend/app/models/` & `backend/app/database/`）**：
   - SQLAlchemy 2.x 映射 15 张表，强制开启 SQLite `PRAGMA foreign_keys=ON`；5 个仓储类封装全部 CRUD 与快照组装逻辑。

---

## 3. 多智能体合同网 + GA/NSGA-II 混合协同机制

系统同时兼具**多 Agent 分布式协商语义可解释性**与 **GA/NSGA-II 全局多目标寻优质量**：

1. **角色实例化**：`create_agent_context(state)` 根据实时产线快照实例化：
   - 1 个调度协调中心（`AGENT_SCHEDULER`）
   - 1 个物料库存协调体（`AGENT_MATERIAL`）
   - 8 个设备代理（`AGENT_DEVICE_M001`~`M008`）
   - 若干订单代理（`AGENT_ORDER_Oxxx`）
2. **合同网四阶段交互**：
   - **CFP**：`AGENT_SCHEDULER` 针对前序关键工序向兼容设备智能体广播招标，同时 `MaterialAgent` 核查 BOM 与在途到货；
   - **PROPOSE**：各 `DeviceAgent` 结合故障窗、人员技能可用性与换型代价返回竞标评估；
   - **GLOBAL OPTIMIZE**：触发成员 D 的多目标遗传算法（带启发式精英种子 + 设备权重基因 + C01~C10 解码修复）产出全局最优与 Pareto 非支配前沿；
   - **ACCEPT / REJECT / INFORM**：依据最终落地方案向中标设备回写 `ACCEPT`（按 `task_id` 及 `(order_id, sequence_no)` 双重对齐）并向未中标方发送 `REJECT`、全网发送 `INFORM`，全部报文持久化至 `agent_messages`。

---

## 4. SimPy 数字孪生同步与 `<5s` 滚动重调度闭环

- **新方案同步机制（`0 -> target_time` 无副作用重建）**：下发新排程或重调度后，为避免中途 SimPy 协程争用旧计划，系统创建干净 `ProductionSimulation` 实例，恢复累计负向物料事件账本 `_material_adjustments`，调用 `apply_schedule` 并快进至当前仿真时钟，保证历史已完工/在制状态严格一致。
- **冷启动恢复**：服务重启后首次查询状态，自动从 `schedule_plans` 读取最近一版方案调用 `apply_schedule` 重建 `_task_runtime`，防止任务进程空表异常。
- **动态扰动 `<5s` 重调度防重入顺序**：
  1. 若 `event_time > simulation_time`，先将 SimPy 引擎推进到爆发时刻 `t_event`；
  2. 先从当前内存抓取 `pre_state` 与 `pre_resources` 传入 `d_reschedule`（冻结 `COMPLETED` 与非故障 `RUNNING` 任务，被故障打断任务按剩余工时续排），避免提前入库导致同一故障窗或补货量被叠加两次；
  3. C01~C10 硬约束断言通过后，再正式写入新增订单/故障窗/物料扣减账本、保存新版 `schedule_id` 与对比结果，并通过 WebSocket 广播 `disturbance_rescheduled`。

---

## 5. 单端口托管与跨盘符部署架构

- **同源托管**：构建态下 Vite 不打包写死后端域名，`http.js` 请求 `/api/v1`，`wsClient.js` 按 `window.location.host` 动态拼接 `ws(s)://<host>/ws/simulation`；FastAPI 在 8000 端口同时服务前端静态页与后端接口，天然适配单机、局域网共享与内网穿透。
- **零环境假设脚本**：[一键启动.bat](../一键启动.bat) 与 [一键打包.bat](../一键打包.bat)（[package_release.py](../scripts/package_release.py)）全部以 `%~dp0` 与 `Path(__file__).resolve()` 动态定位根目录与项目同级输出目录，不依赖特定盘符，并支持通过「恢复初始数据」随时回归出厂 15 订单干净演示起点。
