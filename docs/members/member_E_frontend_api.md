# 成员 E —— 后端核心路由、WebSocket 与 Vue 3 前端控制台

> 对应分支：`feature/api-frontend`  
> 核心目录：`frontend/`、`backend/app/api/{_runtime_bridge,simulation,scheduling,events,experiments}.py`、`backend/app/main.py`  
> 测试：`backend/tests/test_api.py`

---

## 1. 模块职责与交付文件清单

- **后端 HTTP/WS 接口层（`backend/app/api/`）**：
  - `_runtime_bridge.py`：保留传输层 `ConnectionManager` 与 `ws_manager` WebSocket 广播连接池（业务运行时 `RuntimeBridge` 已正式下沉至 `app/services/runtime_context.py`，实现 `api -> services` 清晰分层）。
  - `simulation.py`：调用 `SimulationService`，提供状态/全景聚合查询、启停步进、轻量重置、一键恢复出厂基准数据（`POST /api/v1/simulation/factory-reset`）及 `WS /ws/simulation` 实时双工通道。
  - `scheduling.py`：调用 `SchedulingService`，提供 FIFO/HEURISTIC/GA_CONTRACT_NET/NSGA2 调度触发、方案详情与 Pareto 前沿查询。
  - `events.py`：调用 `EventService`，支持三类突发扰动现场注入与 `<5s` 重调度对比广播。
  - `experiments.py`：调用 `ExperimentService`，提供批量对照实验执行与条件筛选查询。
- **前端工程（`frontend/src/`）**：
  - `api/`（`http.js` 同源 `/api/v1`、[`wsClient.js`](../../frontend/src/api/wsClient.js) 同源动态 `ws(s)://<host>/ws/simulation`、`t21Api.js`）与 `stores/systemStore.js`（含 1x/2x/5x 自动推演定时器与 WS 实时刷新）。
  - `utils/labels.js`：统一中文字典与合同网协商报文白话中文翻译器。
  - `layouts/MainLayout.vue`：深蓝导航侧栏、实时仿真时钟/WS 状态灯、全局顶栏「恢复初始数据」二次确认重置按钮。
  - `components/`：`GanttChart.vue`（ECharts `type: 'custom'` 甘特图，支持蓝色当前仿真推进线与红色扰动时刻线）、`ParetoChart.vue`（交互式 Pareto 散点切方案）、`RescheduleDiffPanel.vue`。
  - `views/` 全中文五大控制台：
    1. `LineMonitorView.vue`（1x/2x/5x 倍速、步进+15 分钟、总进度条、设备矩阵、人员彩色状态标签与实时甘特联动）；
    2. `OrdersResourcesView.vue`（订单生命周期、添单实时同步仿真与设备/物料/人员资源查看）；
    3. `AgentCenterView.vue`（4 步合同网流程、核心/设备/订单 Agent 卡片与白话中文协商日志）；
    4. `SchedulingConsoleView.vue`（多算法对比、Pareto 点选、三类扰动现场注入与前后对比）；
    5. `ExperimentsView.vue`（对照实验一键跑批与相对提升柱状对比图）。
- **单端口宿主与自动化测试**：
  - `backend/app/main.py` 托管 `frontend/dist` 并提供 SPA 路由兜底；
  - `backend/tests/test_api.py`（11 项全流程集成与回归测试）。

---

## 2. 真实引擎接入与单端口部署（已完成）

- **真实引擎全线贯通**：后端 `data_mode` 已全面切换为 `"real_simulation"`，所有仿真步进、设备故障停机、物料扣减、合同网 `CFP/PROPOSE/ACCEPT/INFORM` 报文、GA/NSGA-II 多目标寻优、C01~C10 硬约束断言与 `<5s` 重调度全部由 B/C/D 真实引擎驱动执行。
- **单端口与跨盘符交付**：执行 `npm run build` 生成 [frontend/dist](../../frontend/dist/index.html) 后，仅需运行 [一键启动.bat](../../一键启动.bat) 即可通过 8000 单端口向本机与局域网提供完整前后端服务；通过 [一键打包.bat](../../一键打包.bat) 可在项目同级目录产出干净交付包。

---

## 3. 本地开发、构建与验收命令

```powershell
# 1. 后端路由、WebSocket 与单端口托管测试（在 backend/ 目录）
..\.venv\Scripts\python.exe -m pytest tests/test_api.py -v

# 2. 启动后端服务（在 backend/ 目录）
..\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000

# 3. 前端本地热更新开发（在 frontend/ 目录）
npm run dev

# 4. 前端重新构建静态包（改完 .vue/.js 后更新 frontend/dist，在 frontend/ 目录）
npm run build
```
