# 成员 E 模块说明：后端核心路由、WebSocket 与 Vue 3 前端控制台

## 1. 模块职责与交付文件清单

- **后端路由与联调过渡适配器（`backend/app/api/`）**：
  - `_runtime_bridge.py`：联调过渡适配器与 `ConnectionManager` WebSocket 广播池（读取真实 SQLite 数据，支持 10 项约束自动断言、5 秒内实时重调度对比与 FIFO/GA 对比实验；标记 `data_mode = "adapter_preview"`）。
  - `simulation.py`：仿真状态/总览查询、启动/步进/停止/重置与 `WS /ws/simulation`。
  - `scheduling.py`：调度触发、最新/历史方案查询与 Pareto 前沿查询。
  - `events.py`：插单/设备故障/物料短缺三类扰动实时注入与事件历史查询。
  - `experiments.py`：对照实验执行与结果筛选查询。
- **前端工程（`frontend/src/`）**：
  - `api/`（`http.js`, `t21Api.js`, `wsClient.js`）与 `stores/systemStore.js`。
  - `components/`：`GanttChart.vue`（ECharts `type: 'custom'` 甘特图）、`ParetoChart.vue`（交互式散点图）、`RescheduleDiffPanel.vue`（重调度前后对比面板）。
  - `views/`：`LineMonitorView.vue`、`OrdersResourcesView.vue`、`AgentCenterView.vue`、`SchedulingConsoleView.vue`、`ExperimentsView.vue`。
- **接口自动化测试**：`backend/tests/test_api.py`。

## 2. 本地独立运行与测试命令

```powershell
# 1. 后端路由与 WebSocket 测试（在 backend/ 目录）
..\.venv\Scripts\python.exe -m pytest -v

# 2. 启动后端（在 backend/ 目录）
..\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000

# 3. 启动前端（在 frontend/ 目录）
npm run dev
```

## 3. 联调切换点说明（B/C/D 合入 dev 后）

1. 当 **B（仿真）**、**C（多 Agent）**、**D（算法）** 的模块合入 `dev` 后，成员 A 在 `services/` 完成真实编排。
2. 随后将 `simulation.py`、`scheduling.py`、`events.py`、`experiments.py` 中的 `runtime_bridge.*` 替换为对应的 `Service` 调用，并将 `data_mode` 由 `"adapter_preview"` 切换为 `"real_engine"`，前端顶部横幅与所有可视化图表无需任何改动即可无缝展示真实引擎数据。
