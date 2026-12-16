# 成员 D —— 调度算法与批量实验模块说明

> 对应分支：`feature/algorithms`　｜　代码目录：`backend/app/algorithms/`、`backend/app/experiments/`、`scripts/run_experiments.py`　｜　测试：`backend/tests/test_algorithms*.py` 等四个

## 1. 模块定位与职责边界

实现 FIFO、启发式、GA+合同网 / NSGA-II 多目标调度，C01~C10 十项硬约束独立校验与自动断言，5 秒内动态重调度前后对比，以及 FIFO vs GA 批量对照实验。

**严格边界（规范 §2）**：只依赖 A 的公共契约（`app.schemas` / `app.core.constants`）与本包子模块；不依赖私有 engine、不直接操作数据库 ORM、不碰 FastAPI 路由或 Vue 页面。

## 2. 七个强类型公共入口（规范 §7.3）

| 入口 | 作用 |
| :--- | :--- |
| `run_fifo(orders, resources, config)` | FIFO 基准排程（无换型优化） |
| `run_heuristic(orders, resources, config)` | EDD + 最小换型启发式排程 |
| `optimize(orders, resources, candidate_bids, config)` | GA+合同网多目标优化，返回 Pareto 前沿 |
| `validate_schedule(schedule, resources, orders)` | 独立校验 C01~C10，返回违约清单 |
| `assert_schedule_valid(schedule, resources, orders)` | 有违约则抛 AssertionError |
| `reschedule(current_state, previous_schedule, event, resources, config)` | 5 秒内局部重调度 + 前后对比 |
| `calculate_metrics(schedule, orders, resources)` | 统一口径 KPI 独立重算 |

## 3. 算法设计（文档化要求）

- **染色体编码**：工序排列（订单优先级序列，3 组启发式种子 + 随机双点交换变异）+ 设备选择偏好（四组 `setup_weight/load_weight` 等位基因）双段等价编码；
- **解码器** `decoder.py`：逐工序做选机台（早完工+少换模+均衡）、派持证工人、定时点（前序/释放/物料齐套/故障窗左移插空），是合同网单次中标的物理落地；
- **适应度** `objectives.py`：`0.45×按期交付率 + 0.35×设备利用率 + 0.20×(1−换模惩罚)`，与汇报 KPI 同口径、防作弊（交付率分母为全部订单）；
- **约束修复**：解码器天然满足 C01~C10，返回前再由 `constraints.py` 独立全盘复检，任何违约直接标记 `feasible=False`；
- **随机种子**：默认 42，实验按场景偏移，保证可复现；
- **选择/交叉/变异**：按 weighted_score 精英选择，双点交换变异，非支配排序筛 Pareto 前沿（最多 6 个散点）。

## 4. 十项硬约束（C01~C10）

设备无重叠、工艺路线顺序、释放与前序、设备工艺能力、物料齐套守恒、人员技能与不重叠、已完成任务锁定、在制任务规则、故障窗禁排、时长合法性。逐条实现于 `constraints.py::validate_constraints`。

## 5. 动态重调度策略（答辩重点）

- `COMPLETED` 任务永久冻结（C07）；非故障设备 `RUNNING` 任务保持不动；
- 故障设备上的 `RUNNING` 任务按已加工时长扣减后，仅把剩余工时重排；
- 物料短缺按事件时刻挂账（不回溯 t=0）；紧急插单并入订单池；
- 返回 `RescheduleComparisonSchema`：前后 KPI 差值（`delta_metrics`）、受影响任务列表、真实墙钟耗时（< 5s）。

## 6. 批量实验

```bash
cd backend
python ../scripts/run_experiments.py    # 5 场景 × 2 算法，输出 data/results/experiment_*.json
```

`app/experiments/runner.py::run_batch` 在相同订单/资源副本与种子下对 FIFO 与 GA 公平对照，输出 `ExperimentRecordSchema`（含相对提升% 与百分点差 pp 双口径）。

## 7. 独立运行命令

```bash
cd backend
pytest tests/test_algorithms.py tests/test_constraints.py tests/test_reschedule.py tests/test_experiments.py -q   # 18 passed
pytest tests/ -q    # 全量回归
```

## 8. 已知问题与建模假设

- 换型时间取序列相关矩阵查表值，缺项按 12 分钟保守估计；
- 设备/人员分配由解码器决定，C 模块合同网投标信息（`candidate_bids`）预留注入口但未强制参与决策；
- 物料齐套按全时间线推演，避免"瞬时库存足够但未来穿仓"的误判；
- 墙钟 `runtime_seconds` / `reschedule_seconds` 为真实测量值，天然不可复现，可复现性仅针对确定性 KPI 字段。

## 9. 设计报告素材

- **原理**：GA 双段编码解码、非支配排序（NSGA-II 思想）、约束满足问题（CSP）插空解码、多目标权衡 Pareto 前沿。
- **流程图**：订单序列 → 种群初始化 → 解码（选机/派人/定时）→ 约束复检 → 适应度 → 非支配筛选 → Pareto。
- **参考文献**：
  1. Holland J. H., *Adaptation in Natural and Artificial Systems*, MIT Press, 1992.
  2. Deb K. et al., *A Fast and Elitist Multiobjective Genetic Algorithm: NSGA-II*, IEEE TEVC, 2002.
  3. 序列相关换型时间的柔性作业车间调度研究（课程参考资料）。
