# T21 对比实验方案与指标口径说明

> **状态**：已定稿（与 `scripts/generate_data.py`、`app/algorithms/objectives.py`、`app/experiments/runner.py` 及 `scripts/run_experiments.py` 严格对齐）

---

## 1. 基准算例规格（`seed=42`）

出厂基准算例（`data/generated/benchmark_case.json`）由 [scripts/generate_data.py](../scripts/generate_data.py) 确定性生成：

- **产线设备（8 台）**：CNC 加工段 `M001`/`M002`/`M003`（`M003` 支持跨工序 `P001` 与 `P002`）、焊接热处理段 `M004`/`M005`/`M006`（`M006` 支持 `P002` 与 `P003`）、总装检测段 `M007`/`M008`。
- **工序与产品工艺（3 道工序 × 4 种产品）**：覆盖 `P001`~`P003` 三道标准工序与 4 类产品（对应 `product_routes` 共 12 条路线记录），包含 4×4 序列相关换型规则矩阵（`changeover_rules` 16 条：同型号 0 分钟，跨型号换模切换）。
- **人员与物料**：6 名操作工人/技师（`W001`~`W006`，含多技能持证交叉配置）与 3 种原材料（`MAT001`~`MAT003`，含 6 条在途分批补货计划）。
- **初始待排订单**：15 张基准订单（`O001`~`O015`），含释放时间、交货截止期与优先级权重。

---

## 2. 控制变量对照实验矩阵

批量实验运行器 [backend/app/experiments/runner.py](../backend/app/experiments/runner.py) 采用严格**控制变量法**：每组实验以相同基准种子及偏移生成同一份深拷贝订单/资源场景副本，再分别交由 **`FIFO`（先到先排基线）** 与 **`GA_CONTRACT_NET`（遗传算法 + 多智能体合同网）** 求解：

| 实验编号 | 场景分类（`scenario`） | 种子偏移 | 场景构造方式（`_mutate_scenario`） | 对照算法 | 记录数 |
| :---: | :--- | :---: | :--- | :--- | :---: |
| `EXP001` | `baseline` | `+0` | 交期按 `rng.uniform(0.92, 1.05)` 微调，无动态扰动 | `FIFO` vs `GA_CONTRACT_NET` | 2 条 |
| `EXP002` | `baseline` | `+1` | 同上不同随机偏移，验证基准鲁棒性 | `FIFO` vs `GA_CONTRACT_NET` | 2 条 |
| `EXP003` | `new_order` | `+2` | 追加高优先级紧急插单 `O099`（`A` 型、批量 `8`、释放 `45.0`、交期 `160.0`） | `FIFO` vs `GA_CONTRACT_NET` | 2 条 |
| `EXP004` | `machine_failure` | `+3` | 对 `M002` 写入停机故障时间窗 `[60.0, 115.0]` | `FIFO` vs `GA_CONTRACT_NET` | 2 条 |
| `EXP005` | `material_shortage` | `+4` | 削减首类物料 `stock_quantity`（`max(30.0, stock - 30.0)`） | `FIFO` vs `GA_CONTRACT_NET` | 2 条 |

> 每次全套跑批共生成 **5 组场景 × 2 种算法 = 10 条**可持久化对比记录（支持按 `experiment_ids` 定向跑批或按 `scenario` / `algorithm` 筛选查询）。

---

## 3. 统一指标计算公式（“防作弊”全订单分母口径）

全系统所有算法评估、Pareto 前沿、重调度对比与批量实验共用 [backend/app/algorithms/objectives.py](../backend/app/algorithms/objectives.py) 中的 `compute_objectives()` 口径：

1. **按期交付率（`on_time_delivery_rate`, 单位 `%`）**
   $$\text{on\_time\_delivery\_rate} = \frac{\text{所有工序均完成且末道 } end\_time \le due\_time + 10^{-6} \text{ 的订单数}}{\text{总订单数}} \times 100$$
   > **防作弊约定**：分母强制取全部输入订单总数，绝不剔除未排完或延期订单。
2. **最大完工时间（`makespan`, 单位 仿真分钟）**
   $$\text{makespan} = \max(end\_time)$$
3. **设备净利用率（`machine_utilization`, 单位 `%`）**
   $$\text{machine\_utilization} = \min\left(100.0,\; \frac{\sum processing\_time}{\text{设备总数} \times \text{makespan}} \times 100\right)$$
4. **换型次数与总换型时间（`changeover_count`, `total_setup_time`）**
   - 统计所有 `setup_time > 0` 的工序数量及累加换模耗时。
5. **多目标综合加权得分（`weighted_score`）**
   $$\text{weighted\_score} = 0.45 \times \frac{\text{交付率}}{100} + 0.35 \times \frac{\text{利用率}}{100} + 0.20 \times \left(1 - \min\left(1,\; \frac{\sum setup\_time}{\max(\sum processing\_time, 1)}\right)\right)$$
6. **相对 FIFO 提升双口径（`runner.py::_to_record`）**
   - **百分点差（`on_time_pp_vs_fifo`）**：$\text{pp} = \text{GA交付率} - \text{FIFO交付率}$
   - **相对提升百分比（`on_time_rel_vs_fifo`）**：$\text{rel} = \frac{\text{GA交付率} - \text{FIFO交付率}}{\text{FIFO交付率}} \times 100\%$
   - **利用率相对提升百分比（`util_rel_vs_fifo`）**：$\text{util\_rel} = \frac{\text{GA利用率} - \text{FIFO利用率}}{\text{FIFO利用率}} \times 100\%$

---

## 4. 约束断言门禁、可复现性与运行入口

- **C01~C10 零违约门禁**：每条 `ExperimentRecordSchema` 均校验 `constraint_violations == 0` 且 `assert_passed == True`，未通过硬约束的方案不得入账对比。
- **确定性复现**：在固定 `seed` 下所有确定性指标（交付率、利用率、换型次数、Makespan）100% 可复现；墙钟耗时 `reschedule_seconds` / `runtime_seconds` 为真实测量值。
- **三种运行方式**：
  1. **Web 控制台**：访问「5. 实验对比分析（`/experiments`）」页面点击一键运行对比实验并查看柱状对比图；
  2. **HTTP 接口**：调用 `POST /api/v1/experiments/run` 与 `GET /api/v1/experiments/results`；
  3. **命令行批跑脚本**（在 `backend/` 目录下运行）：
     ```powershell
     python ../scripts/run_experiments.py
     ```
     运行完成后会在 `data/results/` 下生成 `experiment_records.json` 与 `experiment_summary.json` 汇总报告。
