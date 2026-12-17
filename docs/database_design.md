# T21 数据库表结构与 ER 设计说明

> **状态**：已定稿（与 `backend/app/models/` 15 个 ORM 模型、`scripts/init_database.py` 及 `factory_reset` 严格对齐）

---

## 1. 数据库选型与全局约定

- **默认引擎**：SQLite 3（单文件 `data/t21_production.db`），通过 `DATABASE_URL` 兼容切换至 MySQL 8.x（`mysql+pymysql://...`）。
- **连接契约（[session.py](../backend/app/database/session.py)）**：每次建立 SQLite 连接时自动执行 `PRAGMA foreign_keys=ON`，强制校验所有外键关联；所有表继承 `TimestampMixin`，自动维护 `created_at` 与 `updated_at` UTC 时间戳。
- **ORM 集中注册（[models/__init__.py](../backend/app/models/__init__.py)）**：统一导出全部 15 个模型类，确保 `Base.metadata.create_all` 建表完整不漏表。

---

## 2. 15 张表 ER 关系图

```mermaid
erDiagram
    processes ||--o{ machine_processes : "has capability"
    machines ||--o{ machine_processes : "supports"
    processes ||--o{ product_routes : "used in step"
    processes ||--o{ production_tasks : "defines process"
    orders ||--o{ production_tasks : "decomposes into"
    materials ||--o{ material_arrivals : "replenished by"
    schedule_plans ||--o{ schedule_details : "snapshots"

    orders {
        string order_id PK
        string product_type
        int quantity
        int priority
        float release_time
        float due_time
        string status
    }
    machines {
        string machine_id PK
        string machine_type
        string status
        float available_time
        string current_product_type
        text unavailable_windows_json
    }
    processes {
        string process_id PK
        string process_name
    }
    materials {
        string material_id PK
        string material_name
        float stock_quantity
    }
    workers {
        string worker_id PK
        string worker_name
        text skill_types_json
        string status
    }
    schedule_plans {
        string schedule_id PK
        string algorithm_name
        bool feasible
        bool assert_passed
        float runtime_seconds
    }
```

> 说明：业务表均采用自增 `id` 作为内部物理主键，并用带唯一索引的业务编码（如 `order_id`、`machine_id`、`schedule_id`）承担逻辑主键与外键关联目标。

---

## 3. 15 张关系表字段明细

### 3.1 基础工艺与换型配置（3 张表）

1. **`processes`（基础工序字典表）**
   - `id` (Integer PK)、`process_id` (String(32) UNIQUE INDEX, 如 `P001`~`P003`)、`process_name` (String(64))、时间戳字段。
2. **`product_routes`（产品工艺路线表）**
   - 唯一联合约束：`uq_product_seq(product_type, sequence_no)`。
   - 主要字段：`product_type`、`sequence_no`（递增工步序号）、`process_id` (FK -> `processes.process_id`, `RESTRICT`)、`required_skill`、`required_workers`、`material_reqs_json`（单件 BOM JSON）。
3. **`changeover_rules`（序列相关换型时间矩阵表）**
   - 唯一联合约束：`uq_changeover_pair(from_product, to_product)`。
   - 主要字段：`from_product`、`to_product`、`setup_time`（同型号为 `0.0`，跨型号切换为对应换模分钟数）。

### 3.2 设备、物料与人员资源（5 张表）

4. **`machines`（物理加工设备主表）**
   - 主要字段：`machine_id` (UNIQUE INDEX, `M001`~`M008`)、`machine_type`、`status` (`IDLE`/`BUSY`/`DOWN`/`MAINTENANCE`)、`available_time`、`current_product_type`、`current_task_id`、`unavailable_windows_json`。
5. **`machine_processes`（设备-工序柔性能力映射表）**
   - 唯一联合约束：`uq_machine_process(machine_id, process_id)`。
   - 主要字段：`machine_id` (FK -> `machines.machine_id`, `CASCADE`)、`process_id` (FK -> `processes.process_id`, `CASCADE`)、`unit_processing_time`（分钟/件）。
6. **`materials`（原材料库存主表）**
   - 主要字段：`material_id` (UNIQUE INDEX, `MAT001`~`MAT003`)、`material_name`、`stock_quantity`（`t=0` 期初可用库存）。
7. **`material_arrivals`（原材料在途分批补货计划表）**
   - 主要字段：`material_id` (FK -> `materials.material_id`, `CASCADE`)、`arrival_time`（入库仿真分钟）、`quantity`（到货数量）。
8. **`workers`（产线操作工人与技师表）**
   - 主要字段：`worker_id` (UNIQUE INDEX, `W001`~`W006`)、`worker_name`、`skill_types_json`（持证技能 JSON 数组）、`status` (`IDLE`/`BUSY`/`OFF_DUTY`)、`available_time`。

### 3.3 订单、生产任务与调度版本（4 张表）

9. **`orders`（生产订单主表）**
   - 主要字段：`order_id` (UNIQUE INDEX, `O001`...)、`product_type`、`quantity`、`priority`、`release_time`、`due_time`、`status` (`PENDING`/`SCHEDULED`/`PROCESSING`/`COMPLETED`/`CANCELLED`)。
10. **`production_tasks`（生产任务实时状态表）**
    - 主要字段：`task_id` (UNIQUE INDEX)、`order_id` (FK -> `orders.order_id`, `CASCADE`)、`product_type`、`process_id` (FK -> `processes.process_id`, `RESTRICT`)、`sequence_no`、`machine_id`、`worker_ids_json`、`setup_time`、`processing_time`、`start_time`、`end_time`、`status`。
11. **`schedule_plans`（调度方案版本主表）**
    - 主要字段：`schedule_id` (UNIQUE INDEX, `SCH001`...)、`algorithm_name`、`feasible`、`assert_passed`、`objective_json`（6 项核心 KPI）、`pareto_front_json`（非支配前沿散点）、`runtime_seconds`。
12. **`schedule_details`（调度方案甘特图明细历史快照表）**
    - 主要字段：`schedule_id` (FK -> `schedule_plans.schedule_id`, `CASCADE`)、`task_id`、`machine_id`、`worker_ids_json`、`setup_time`、`start_time`、`end_time`。
    - **设计目的**：使重调度前后甘特 Diff 对比能保留旧版本排程明细而不被 `production_tasks` 新方案覆盖。

### 3.4 多智能体消息、动态扰动与对照实验（3 张表）

13. **`agent_messages`（合同网协商通信日志表）**
    - 主要字段：`message_id` (UNIQUE INDEX, `MSG0001`...)、`sender`、`receiver`、`message_type` (`CFP`/`PROPOSE`/`ACCEPT`/`REJECT`/`INFORM`/`FAILURE`)、`task_id`、`payload_json`、`simulation_time`。
14. **`simulation_events`（动态扰动事件记录表）**
    - 主要字段：`event_id` (UNIQUE INDEX, `EVT001`...)、`event_type` (`NEW_ORDER`/`MACHINE_FAILURE`/`MATERIAL_SHORTAGE`)、`event_time`、`payload_json`、`reschedule_seconds`、`status` (`PENDING`/`PROCESSED`/`FAILED`)。
15. **`experiment_results`（批量对照实验记录表）**
    - 主要字段：`experiment_id` (INDEX, 同组可存多算法)、`scenario`、`algorithm_name`、`seed`、`metrics_json`（含相对 FIFO 提升指标）、`assert_passed`。

---

## 4. 外键约束初始化与出厂恢复顺序

在严格外键开启（`PRAGMA foreign_keys=ON`）条件下，全库灌库与清库必须遵守拓扑顺序：

1. **写入顺序（[init_database.py](../scripts/init_database.py) / `_seed_benchmark_into_session`）**：
   - `processes` (`flush`) → `machines` (`flush`) → `machine_processes` → `product_routes` → `changeover_rules` → `materials` (`flush`) → `material_arrivals` → `workers` → `orders` → `commit`。
2. **「恢复初始数据」清库顺序（`RuntimeBridge.factory_reset`）**：
   - 先删除全部子表和流水表：`schedule_details` → `production_tasks` → `schedule_plans` → `agent_messages` → `simulation_events` → `experiment_results` → `material_arrivals` → `machine_processes` → `product_routes` → `changeover_rules`；
   - 再删除父表：`orders` → `machines` → `materials` → `workers` → `processes`；
   - 然后按写入顺序重新灌入 15 订单出厂基准数据并提交，确保无论在文件库还是内存测试库均零外键报错。
