# 成员 B —— 数字孪生与仿真模块说明

> 对应分支：`feature/simulation`　｜　代码目录：`backend/app/simulation/`　｜　测试：`backend/tests/test_simulation.py`

## 1. 模块定位与职责边界

本模块基于 **SimPy 离散事件引擎**实现数字孪生产线，真实执行以下物理行为（规范 §7.1 硬性要求，严禁"Python 循环改字典"伪装仿真）：

- 工序按计划开工时刻占用/释放设备（`simpy.Resource`，容量 1）与持证工人；
- 序列相关换型等待（`setup_time`）与净加工耗时（`processing_time`）用 `yield env.timeout(...)` 真实推进；
- 物料按 BOM 定额在完工时刻扣减，在途补货于到货时刻入库；
- 设备故障写入不可用时间窗，加工进程自动避让停机区间。

**严格边界**：只依赖 A 的公共契约（`app.schemas` / `app.core.constants`）与 SimPy，不导入 `agents` / `algorithms` / `database` / 任何私有 `engine` 内核；不自行实现全局调度算法或 Agent 协议。

## 2. 五个强类型公共入口（规范 §7.1）

| 入口 | 签名 | 作用 |
| :--- | :--- | :--- |
| `create_simulation` | `(config: SimulationConfigSchema) -> ProductionSimulation` | 由订单+资源快照初始化 SimPy 产线 |
| `apply_schedule` | `(simulation, schedule: ScheduleResultSchema) -> dict` | 下发调度方案，整体替换旧未开工计划 |
| `run_simulation` | `(simulation, until: float) -> SimulationStateSchema` | 推进仿真时钟到指定分钟并返回快照 |
| `get_simulation_state` | `(simulation) -> SimulationStateSchema` | 只读状态快照，无副作用 |
| `inject_simulation_event` | `(simulation, event: DisturbanceEventSchema) -> EventInjectionResultSchema` | 注入插单/设备故障/物料短缺三类扰动 |

## 3. 输入 / 输出契约

- **输入**：`SimulationConfigSchema`（`seed` + `orders` + `resources`）；`ScheduleResultSchema`（任务级设备/人员/时间分配）；`DisturbanceEventSchema`（三类事件载荷）。
- **输出**：`SimulationStateSchema`（设备/订单/任务/物料/人员五类只读视图）；`EventInjectionResultSchema`（受理结果与受影响任务 ID）。
- **接入点**：`ProductionSimulation.to_runtime_payload()` 返回 `data_mode="real_simulation"` 载荷，供 A/E 把现有 `RuntimeBridge` 的 `adapter_preview` 过渡实现替换为真实仿真引擎，HTTP/WebSocket 契约不变。

## 4. 独立运行命令

```bash
cd backend
pip install -r requirements.txt
pytest tests/test_simulation.py -q      # 预期 5 passed
```

## 5. 测试覆盖

1. `test_full_simulation_pipeline`：五入口贯通 + SimPy 真实推进，验证工序由 SCHEDULED 转 COMPLETED；
2. `test_machine_failure_injection`：故障窗写入与受影响任务识别、设备 DOWN 状态；
3. `test_material_shortage_injection`：物料在事件时刻挂账扣减与紧急补货；
4. `test_new_order_injection`：插单并入订单池；
5. `test_runtime_payload_bridge`：真实仿真接入点载荷校验。

## 6. 已知问题与建模假设

- 任务级"设备/人员分配"由 D 的调度方案给定，仿真阶段不重新决策，仅验证其在资源约束下的执行；
- 换型时间取调度方案下发的 `setup_time`，仿真不重复推导序列相关换型矩阵；
- 物料短缺按"事件时刻挂账"处理，不回溯扣减 t=0 期初库存，避免历史任务假性违约；
- 单次 `run_until` 目标时刻必须单调不减，否则抛 `ValueError`（与 A 的 `RuntimeBridge.step` 口径一致）。

## 7. 设计报告素材

- **原理**：离散事件仿真（DES）三要素——事件队列、仿真时钟、资源争用；SimPy 的 `Environment` 事件调度与 `Resource` 容量约束建模。
- **流程图**：`create_simulation → apply_schedule → (build processes) → env.run(until) → get_state`，事件注入旁路改写资源账本。
- **参考文献**：
  1. SimPy 官方文档，*Discrete-event simulation with SimPy*，https://simpy.readthedocs.io/
  2. Banks J., Carson J. S., *Discrete-Event System Simulation*, 5th ed., Pearson, 2010.
  3. 数字孪生五维模型及在车间调度中的应用综述（课程参考资料）。
