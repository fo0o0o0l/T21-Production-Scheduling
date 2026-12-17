# 成员 A —— 核心骨架、数据持久层与业务编排服务说明

> 对应基础分支：`feature/core-data`（以及集成完善的 `feature/api-frontend`）  
> 核心目录：`backend/app/core/`、`backend/app/schemas/`、`backend/app/models/`、`backend/app/database/`、`backend/app/services/`、`backend/app/main.py`、`scripts/`

---

## 1. 模块职责与交付清单

成员 A 承担全系统公共基础设施、强类型契约、15 张关系表建模、业务编排层与跨端集成交付：

1. **核心配置、常量与异常（`backend/app/core/`）**：
   - `config.py`：读取环境配置与 SQLite/MySQL 数据库 URL（默认 `data/t21_production.db`）；
   - `constants.py`：全系统共享枚举（`AlgorithmType`、`EventType`、`OrderStatus`、`MachineStatus`、`WorkerStatus`、`TaskStatus`、`MessageType`、`EventStatus`）及 Agent ID 生成辅助函数；
   - `exceptions.py`：定义 `AppError`、`NotFoundError`（4040）、`ConflictError`（4090）、`BusinessValidationError`（4221）。
2. **跨模块公共契约（`backend/app/schemas/`）**：
   - 定义订单、设备/工艺/换型/物料/人员资源快照、调度结果与 Pareto 前沿、C01~C10 约束违约明细、动态扰动与重调度前后对比、Agent 上下文/协商报文、实验记录与统一响应 `ApiResponse[T]`。
3. **ORM 模型与仓储层（`backend/app/models/` & `backend/app/database/`）**：
   - 集中注册 15 张表（含严格 `PRAGMA foreign_keys=ON` 外键关联）；
   - 封装 `OrderRepository`、`ResourceRepository`、`ScheduleRepository`、`AgentEventRepository`、`ExperimentRepository`。
4. **完整业务编排服务层（`backend/app/services/`）**：
   - [runtime_context.py](../../backend/app/services/runtime_context.py)：核心运行时总控 `RuntimeBridge`（协调 DB 持久化 + SimPy 仿真实例 + 合同网协商 + 算法优化/重调度 + 出厂重灌 `factory_reset`）；
   - [order_service.py](../../backend/app/services/order_service.py)：订单 CRUD 与跨表工艺路线校验、状态机守卫；
   - [simulation_service.py](../../backend/app/services/simulation_service.py)：仿真状态、全景聚合、启停步进、轻量重置与出厂恢复服务；
   - [scheduling_service.py](../../backend/app/services/scheduling_service.py)：智能排产、最新方案/详情检索与 Pareto 查询服务；
   - [event_service.py](../../backend/app/services/event_service.py)：三类动态扰动注入与 `<5s` 重调度编排服务；
   - [experiment_service.py](../../backend/app/services/experiment_service.py)：批量对照实验运行与筛选服务。
5. **FastAPI 应用总入口与交付工具（`backend/app/main.py` & `scripts/`）**：
   - `main.py`：白名单路由自动扫描挂载、全局异常收敛、`frontend/dist` 单端口托管与历史路由兜底、CORS 局域网放行；
   - [generate_data.py](../../scripts/generate_data.py)、[init_database.py](../../scripts/init_database.py)：生成可复现基准算例并幂等建库灌表；
   - [package_release.py](../../scripts/package_release.py)、[一键启动.bat](../../一键启动.bat)、[一键打包.bat](../../一键打包.bat)：跨盘符单端口启动与精简白名单交付包生成。

---

## 2. 独立验收命令与测试覆盖

```powershell
# 1. 初始化 SQLite 15 张表与基准算例（仓库根目录）
python scripts/init_database.py --reset

# 2. 运行成员 A 核心、仓储、服务编排测试（backend/ 目录）
..\.venv\Scripts\python.exe -m pytest tests/test_core_contracts.py tests/test_repositories_and_app.py tests/test_order_service.py tests/test_services_layer.py -v
```

测试覆盖：`Schema` 枚举与校验边界、15 表灌库外键拓扑、仓储 CRUD 与冲突拦截、`OrderService` 状态机与工艺校验、四大新 `Service` 脱离 HTTP 闭环验证、单端口入口异常隔离及 `factory_reset`。
