# T21 需求分析与任务书追踪

> **状态**：已定稿（已与真实代码实现、前端五大控制台页面及全套 pytest 自动化验收测试完全对齐）

---

## 1. 系统建设背景与端到端业务闭环

面向多品种、小批量离散制造车间的柔性作业车间调度问题（FJSP），传统静态排程（如 FIFO）存在以下痛点：
- 忽视序列相关换型耗时与物料在途补货时刻，排产方案落地易冲突；
- 产线遇到紧急插单、设备突发故障或物料短缺时只能人工推倒重排，响应慢且易违背约束。

T21 系统构建了完整端到端数字孪生与多智能体动态调度闭环：

**产线数字孪生建模 → 订单与工艺分解 → 多智能体合同网协同 + 遗传/NSGA-II 全局寻优 → 突发扰动实时注入 → 局部滚动重调度（`<5s` + 前后指标/甘特对比） → 批量对照实验绩效评估**

---

## 2. 功能需求与代码/测试追踪矩阵（F01–F12）

| 编号 | 需求模块 | 核心功能要求 | 主责代码落地位置 | 自动化验证用例 |
| :---: | :--- | :--- | :--- | :--- |
| **F01** | 产线数字孪生建模 | 8 台柔性设备、3 道工序（`P001`~`P003`）、4×4 换型矩阵、3 类物料及分批补货、6 名多技能人员 | [scripts/generate_data.py](../scripts/generate_data.py)、[app/models/](../backend/app/models/)、[app/simulation/](../backend/app/simulation/) | `test_core_contracts.py`、`test_simulation.py` |
| **F02** | SimPy 离散事件推进 | `yield env.timeout(...)` 推进换型与净加工，自动避让故障停机窗，完工自动扣料、到货自动入库 | [app/simulation/production_line.py](../backend/app/simulation/production_line.py)、[app/simulation/engine.py](../backend/app/simulation/engine.py) | `test_simulation.py::test_full_simulation_pipeline`、`test_api.py::test_cold_start_step_after_persisted_schedule` |
| **F03** | 多智能体角色体系 | 实例化 OrderAgent / DeviceAgent / MaterialAgent / SchedulerAgent 四类协同主体及实时活跃状态 | [app/agents/](../backend/app/agents/)、[app/api/agents.py](../backend/app/api/agents.py) | `test_agents.py::test_create_agent_context` |
| **F04** | FIPA 合同网协商 | `CFP → PROPOSE → ACCEPT/REJECT → INFORM` 分布式招标竞标与可追溯通信日志 | [app/agents/environment.py](../backend/app/agents/environment.py)、[frontend/src/views/AgentCenterView.vue](../frontend/src/views/AgentCenterView.vue) | `test_agents.py::test_negotiate_and_optimize_contract_net` |
| **F05** | 基准规则与智能优化 | 支持 `FIFO`、`HEURISTIC`、`GA_CONTRACT_NET` 与 `NSGA2` 四类算法求解与一键对比 | [app/algorithms/scheduler.py](../backend/app/algorithms/scheduler.py)、[app/services/scheduling_service.py](../backend/app/services/scheduling_service.py) | `test_algorithms.py`、`test_api.py::test_scheduling_fifo_ga_and_pareto` |
| **F06** | 多目标 Pareto 权衡 | 产出非支配解集，支持前端散点图交互点击并切换对应方案指标与甘特图 | [app/algorithms/genetic.py](../backend/app/algorithms/genetic.py)、[ParetoChart.vue](../frontend/src/components/ParetoChart.vue) | `test_algorithms.py::test_ga_optimize_with_pareto` |
| **F07** | 十项硬约束独立断言 | 独立复检 C01~C10 约束，不通过直接标记 `feasible=False` 或触发 `AssertionError` | [app/algorithms/constraints.py](../backend/app/algorithms/constraints.py) | `test_constraints.py`（7 项专项测试） |
| **F08** | 三类动态扰动重调度 | 现场填写参数实时注入 `NEW_ORDER`、`MACHINE_FAILURE`、`MATERIAL_SHORTAGE`，锁定已完工/非故障在制任务滚动重排 | [app/algorithms/rescheduler.py](../backend/app/algorithms/rescheduler.py)、[app/services/event_service.py](../backend/app/services/event_service.py) | `test_reschedule.py`、`test_api.py::test_events_inject_three_disturbances_under_5s` |
| **F09** | 重调度前后多维对比 | 返回前后 KPI 差值（`delta_metrics`）、受影响任务清单、墙钟耗时及带红线标识甘特对比 | [RescheduleDiffPanel.vue](../frontend/src/components/RescheduleDiffPanel.vue)、[GanttChart.vue](../frontend/src/components/GanttChart.vue) | `test_api.py::test_events_inject_three_disturbances_under_5s` |
| **F10** | 订单生命周期管理 | 支持 15 基准订单展示、手动新建订单（跨表校验证件工艺路线）、状态变更、实时同步仿真 | [app/services/order_service.py](../backend/app/services/order_service.py)、[OrdersResourcesView.vue](../frontend/src/views/OrdersResourcesView.vue) | `test_order_service.py`、`test_api.py::test_order_sync_agent_live_status_and_clean_reset` |
| **F11** | WebSocket 实时监控 | 1x/2x/5x 倍速推演、步进 +15 分钟、总进度条、设备矩阵、人员彩色状态标签与蓝线甘特同步 | [app/api/simulation.py](../backend/app/api/simulation.py)、[LineMonitorView.vue](../frontend/src/views/LineMonitorView.vue) | `test_api.py::test_websocket_simulation_stream` |
| **F12** | 批量对照实验评估 | 同种子公平跑 FIFO vs GA 多场景实验，计算相对提升（`%`）与百分点差（`pp`），落库渲染图表 | [app/experiments/runner.py](../backend/app/experiments/runner.py)、[ExperimentsView.vue](../frontend/src/views/ExperimentsView.vue) | `test_experiments.py`、`test_api.py::test_experiments_run_and_filter` |

---

## 3. 核心性能验收指标

| 指标项 | 任务书要求目标 | 代码保障机制与校验位置 |
| :--- | :--- | :--- |
| **准时交付率提升** | 相对 FIFO 提升 `>= 15%` | 双段编码染色体 + 交期优先启发式种子 + `0.45` 交付率主权重（`objectives.py` / `runner.py`） |
| **设备利用率提升** | 相对 FIFO 提升 `>= 10%` | 设备负荷均衡偏好基因 + 序列换型最小化插空解码（`decoder.py`） |
| **动态重调度响应耗时** | 扰动注入到返回新方案 `<= 5.0 s` | 局部锁定 `COMPLETED` / 非故障 `RUNNING` 后基于原序列快速重解码（`rescheduler.py`，实测通常 `< 0.5 s`） |
| **硬约束违约率** | `0%`（`assert_passed == True`） | 所有排产、重调度与实验产出均经过 `validate_constraints` 对 C01~C10 独立复核（`constraints.py`） |

---

## 4. 非功能与工程交付要求（已完成）

- **全中文工程交互**：5 大控制台页面、业务状态徽章、合同网协商日志均已中文化（[labels.js](../frontend/src/utils/labels.js)）。
- **两档数据重置隔离**：支持轻量**「重置仿真」**（仅清时钟与故障窗）和全局**「恢复初始数据」**（清库重建 15 订单出厂状态）。
- **单端口零依赖交付**：FastAPI 8000 单端口托管 `frontend/dist` + `/api/v1` + `/ws/simulation`，配套 [一键启动.bat](../一键启动.bat) 与跨盘符 [一键打包.bat](../一键打包.bat)。
