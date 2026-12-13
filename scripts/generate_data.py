"""T21 标准基准算例生成器脚本：生成确定性可复现的 8 设备 / 3 工序 / 4 产品 / 15 订单及 3 类示例扰动数据集。

【模块定位】
- 本脚本产出的 `data/generated/benchmark_case.json` 是全组 5 人开发与实验评测的“公共起跑线”：
  1. 成员 A 通过 `init_database.py` 将其灌入 SQLite；
  2. 成员 B（仿真）、C（多智能体）、D（优化算法）开发和单测都基于这份算例校验；
  3. 固定随机种子 `seed=42` 保证每次运行生成的订单批量、工期与扰动参数分毫不差，确保实验可复现。

【调用方】命令行手动运行 `python scripts/generate_data.py`、`scripts/init_database.py`、`backend/tests/conftest.py`。
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

# =====================================================================
# 运行路径兼容注入
# 为什么手动往 sys.path 插入 backend/？
# 因为脚本放在仓库根的 scripts/ 下，直接执行 `python scripts/generate_data.py` 时
# Python 默认不会把兄弟目录 backend/ 加入导包搜索路径，如果不 insert 会报 ModuleNotFoundError: No module named 'app'。
# =====================================================================
PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.constants import EventStatus, EventType, MachineStatus, OrderStatus, WorkerStatus
from app.schemas import (
    BenchmarkCaseSchema,
    ChangeoverRuleSchema,
    DisturbanceEventSchema,
    MachineFailurePayloadSchema,
    MachineSchema,
    MaterialArrivalSchema,
    MaterialRequirementSchema,
    MaterialSchema,
    MaterialShortagePayloadSchema,
    NewOrderPayloadSchema,
    OrderSchema,
    ProcessStepSchema,
    ResourceSnapshotSchema,
    WorkerSchema,
)


def build_machines() -> list[MachineSchema]:
    """构造 8 台存在柔性替代能力与异构加工速度的产线物理设备（M001~M008）。

    【设计巧思 — 为什么要设置 M003 / M006 柔性跨工序机台与工时差异？】
    - 专机（如 M001 只能加工 P001，单件耗时 2.0 min）效率高但缺乏灵活性；
    - 复合柔性机台（如 M003 既能加工 P001 也能加工 P002，但单件稍慢）能在专机拥堵或故障停机时充当救火备机！
    这种柔性作业车间（FJSP）结构正是验证多 Agent 合同网竞标和遗传算法智能分派价值的关键所在。
    【调用方】本文件 `generate_benchmark_case`。
    """
    return [
        # CNC 加工段（专机 M001 更快、M002 次之、复合机 M003 可支援焊接段 P002）
        MachineSchema(
            machine_id="M001",
            machine_type="CNC",
            process_ids=["P001"],
            processing_times={"P001": 2.0},
            status=MachineStatus.IDLE,
        ),
        MachineSchema(
            machine_id="M002",
            machine_type="CNC",
            process_ids=["P001"],
            processing_times={"P001": 2.5},
            status=MachineStatus.IDLE,
        ),
        MachineSchema(
            machine_id="M003",
            machine_type="CNC_FLEX",
            process_ids=["P001", "P002"],
            processing_times={"P001": 2.8, "P002": 3.2},
            status=MachineStatus.IDLE,
        ),
        # 焊接热处理段（M004/M005 专机，M006 可支援总装段 P003）
        MachineSchema(
            machine_id="M004",
            machine_type="WELD",
            process_ids=["P002"],
            processing_times={"P002": 2.6},
            status=MachineStatus.IDLE,
        ),
        MachineSchema(
            machine_id="M005",
            machine_type="WELD",
            process_ids=["P002"],
            processing_times={"P002": 3.0},
            status=MachineStatus.IDLE,
        ),
        MachineSchema(
            machine_id="M006",
            machine_type="WELD_FLEX",
            process_ids=["P002", "P003"],
            processing_times={"P002": 3.4, "P003": 2.5},
            status=MachineStatus.IDLE,
        ),
        # 总装检测段（M007/M008 专机）
        MachineSchema(
            machine_id="M007",
            machine_type="ASSEMBLY",
            process_ids=["P003"],
            processing_times={"P003": 2.0},
            status=MachineStatus.IDLE,
        ),
        MachineSchema(
            machine_id="M008",
            machine_type="ASSEMBLY",
            process_ids=["P003"],
            processing_times={"P003": 2.2},
            status=MachineStatus.IDLE,
        ),
    ]


def build_process_routes() -> list[ProcessStepSchema]:
    """构造 A/B/C/D 四种产品的 3 道工序工艺路线（含工序先后顺序差异、人员技能要求及单件物料消耗 BOM）。

    【设计亮点】
    - 产品 A/B 为 `P001 -> P002 -> P003` 标准流水顺序；
    - 产品 C 为 `P001 -> P003 -> P002`、产品 D 为 `P002 -> P001 -> P003`（非流水逆序路径），
      打破纯流水线假定，使工序先后约束（C03）和车间回流路径真实存在调度博弈空间。
    【调用方】本文件 `generate_benchmark_case`。
    """
    route_configs = {
        "A": [("P001", "精密机加工", "SKILL_CNC", "MAT001", 1.0), ("P002", "焊接热处理", "SKILL_WELD", "MAT002", 1.0), ("P003", "总装检测", "SKILL_ASSEMBLY", "MAT003", 1.0)],
        "B": [("P001", "精密机加工", "SKILL_CNC", "MAT001", 1.2), ("P002", "焊接热处理", "SKILL_WELD", "MAT002", 0.8), ("P003", "总装检测", "SKILL_ASSEMBLY", "MAT003", 1.0)],
        "C": [("P001", "精密机加工", "SKILL_CNC", "MAT001", 0.8), ("P003", "总装检测", "SKILL_ASSEMBLY", "MAT003", 1.2), ("P002", "焊接热处理", "SKILL_WELD", "MAT002", 1.0)],
        "D": [("P002", "焊接热处理", "SKILL_WELD", "MAT002", 1.2), ("P001", "精密机加工", "SKILL_CNC", "MAT001", 1.0), ("P003", "总装检测", "SKILL_ASSEMBLY", "MAT003", 1.0)],
    }
    steps: list[ProcessStepSchema] = []
    # 展开字典构造 4×3 = 12 条 ProcessStepSchema，seq 从 1 严格递增
    for product_type, items in route_configs.items():
        for seq, (proc_id, proc_name, skill, mat_id, qty_per_unit) in enumerate(items, start=1):
            steps.append(
                ProcessStepSchema(
                    process_id=proc_id,
                    product_type=product_type,
                    sequence_no=seq,
                    process_name=proc_name,
                    required_skill=skill,
                    required_workers=1,
                    material_requirements=[
                        MaterialRequirementSchema(material_id=mat_id, quantity_per_unit=qty_per_unit)
                    ],
                )
            )
    return steps


def build_changeover_rules() -> list[ChangeoverRuleSchema]:
    """构造 4×4 非对称序列相关换型时间矩阵（共 16 条规则）。

    【业务含义】
    - 同型号连续加工（如 `A -> A`）换模时间为 `0.0` 分钟；
    - 跨型号切换需要耗费 `10.0 ~ 24.0` 分钟换装夹具，且 `A -> B (12)` 与 `B -> A (14)` 不对称；
    - 该矩阵会倒逼优化算法（GA / NSGA-II）把同型号订单适当合批，显著拉开与 FIFO 盲目排队的换型差距！
    【调用方】本文件 `generate_benchmark_case`。
    """
    matrix = {
        "A": {"A": 0.0, "B": 12.0, "C": 18.0, "D": 15.0},
        "B": {"A": 14.0, "B": 0.0, "C": 10.0, "D": 20.0},
        "C": {"A": 22.0, "B": 12.0, "C": 0.0, "D": 16.0},
        "D": {"A": 16.0, "B": 24.0, "C": 14.0, "D": 0.0},
    }
    rules: list[ChangeoverRuleSchema] = []
    for from_p, row in matrix.items():
        for to_p, setup_time in row.items():
            rules.append(
                ChangeoverRuleSchema(from_product=from_p, to_product=to_p, setup_time=setup_time)
            )
    return rules


def build_materials() -> list[MaterialSchema]:
    """构造 3 种核心原材料的初期库存与分两批到库的在途补货计划（MAT001~MAT003）。

    【数值校准说明（防坑设计）】
    15 张基准订单总消耗每种物料约 150~160 单位：
    - `t=0` 初始库存仅给 `90~100`（故意让初期库存无法一次性喂饱全部 15 单，真实触发 C05 齐套约束与等待补货逻辑）；
    - `t=80.0` 和 `t=160.0` 分别到货两批补货，使总供给达到 `225~235`（远超需求总和），
      确保即使发生额外紧急插单或轻微减损，只要合理推迟部分任务等待补货，算例依然 100% 数学可行！
    【调用方】本文件 `generate_benchmark_case`。
    """
    return [
        MaterialSchema(
            material_id="MAT001",
            material_name="合金结构毛坯件",
            stock_quantity=95.0,
            replenishments=[
                MaterialArrivalSchema(arrival_time=80.0, quantity=65.0),
                MaterialArrivalSchema(arrival_time=160.0, quantity=70.0),
            ],
        ),
        MaterialSchema(
            material_id="MAT002",
            material_name="特种焊丝与保护辅料",
            stock_quantity=90.0,
            replenishments=[
                MaterialArrivalSchema(arrival_time=80.0, quantity=65.0),
                MaterialArrivalSchema(arrival_time=160.0, quantity=70.0),
            ],
        ),
        MaterialSchema(
            material_id="MAT003",
            material_name="精密总装标准组件",
            stock_quantity=100.0,
            replenishments=[
                MaterialArrivalSchema(arrival_time=80.0, quantity=60.0),
                MaterialArrivalSchema(arrival_time=160.0, quantity=70.0),
            ],
        ),
    ]


def build_workers() -> list[WorkerSchema]:
    """构造 6 名含交叉持证多能工在内的产线人员资源（W001~W006）。

    【人数平衡设计】6 名工人搭配 8 台机台，意味着同时最多只能开动 6 台机台，
    且每种技能（CNC/WELD/ASSEMBLY）各有 3 人具备资质（1 名专工 + 2 名跨岗多能工），
    既能在高峰期产生人员争夺（触发 C06/C07 人员约束），又不至于无人可用造成死锁。
    【调用方】本文件 `generate_benchmark_case`。
    """
    return [
        WorkerSchema(worker_id="W001", worker_name="张工", skill_types=["SKILL_CNC"], status=WorkerStatus.IDLE),
        WorkerSchema(worker_id="W002", worker_name="李工", skill_types=["SKILL_CNC", "SKILL_WELD"], status=WorkerStatus.IDLE),
        WorkerSchema(worker_id="W003", worker_name="王工", skill_types=["SKILL_WELD"], status=WorkerStatus.IDLE),
        WorkerSchema(worker_id="W004", worker_name="赵工", skill_types=["SKILL_WELD", "SKILL_ASSEMBLY"], status=WorkerStatus.IDLE),
        WorkerSchema(worker_id="W005", worker_name="陈工", skill_types=["SKILL_ASSEMBLY"], status=WorkerStatus.IDLE),
        WorkerSchema(worker_id="W006", worker_name="周工", skill_types=["SKILL_CNC", "SKILL_ASSEMBLY"], status=WorkerStatus.IDLE),
    ]


def generate_benchmark_case(seed: int = 42, order_count: int = 15) -> BenchmarkCaseSchema:
    """按固定随机种子组装完整基准算例对象（包含资源快照、随机订单集及 3 条标准示例扰动事件）。

    【调用方】本文件 `main()`、`init_database.load_or_create_benchmark`、`tests/conftest.py`。
    【参数说明】
    - seed：局部随机数发生器 `random.Random(seed)` 的种子（不污染全局 random 状态）；
    - order_count：基础订单数量（默认 15 单，生成 O001~O015）。
    """
    # 步骤 1：使用独立局部 Random 实例保证可复现性
    rng = random.Random(seed)
    machines = build_machines()
    process_routes = build_process_routes()
    changeover_rules = build_changeover_rules()
    materials = build_materials()
    workers = build_workers()

    # 步骤 2：交替轮转生成 A/B/C/D 四类产品订单，并按交期紧度公式构造高竞争压力负荷
    # 算理说明：单件 3 道工序平均总加工时间约 7.2 分钟；
    # 乘以 tightness (1.30~2.05) 并加 40 分钟缓冲，使得 FIFO 会因频繁换模导致部分订单延期，而 GA 优化可大幅提高按期率！
    product_types = ["A", "B", "C", "D"]
    orders: list[OrderSchema] = []
    for idx in range(1, order_count + 1):
        product = product_types[(idx - 1) % len(product_types)]
        quantity = rng.randint(6, 14)
        priority = rng.choices([1, 2, 3], weights=[0.5, 0.35, 0.15], k=1)[0]
        # 每 3 个订单分批释放，避免全厂订单在 t=0 同时涌入失去动态到达特性
        release_time = round(float((idx - 1) // 3 * 12 + rng.randint(0, 8)), 1)
        min_proc_total = quantity * 7.2
        # 加急高优订单（priority=3）交期更紧凑，考验优先调度策略
        tightness = rng.uniform(1.45, 2.05) if priority < 3 else rng.uniform(1.30, 1.65)
        due_time = round(release_time + min_proc_total * tightness + 40.0, 1)
        orders.append(
            OrderSchema(
                order_id=f"O{idx:03d}",
                product_type=product,
                quantity=quantity,
                priority=priority,
                release_time=release_time,
                due_time=due_time,
                status=OrderStatus.PENDING,
            )
        )

    # 步骤 3：构造 3 条覆盖任务书全部突发场景的标准示例扰动事件（供测试与一键演示使用）
    # 注意：这 3 条示例事件保存在 benchmark_case.json 的 sample_events 字段中，
    # init_database.py 默认只灌入基础订单与资源，不会在开局就把故障预先注入到运行库。
    rush_order = OrderSchema(
        order_id=f"O{order_count + 1:03d}",
        product_type="B",
        quantity=10,
        priority=3,
        release_time=75.0,
        due_time=195.0,
        status=OrderStatus.PENDING,
    )

    sample_events = [
        # 示例事件 1：t=75.0 突发优先级 3 紧急插单 O016
        DisturbanceEventSchema(
            event_id="EVT001",
            event_type=EventType.NEW_ORDER,
            event_time=75.0,
            payload=NewOrderPayloadSchema(order=rush_order).model_dump(mode="json"),
            status=EventStatus.PENDING,
        ),
        # 示例事件 2：t=90.0 设备 M002 发生主轴过热停机 [90.0, 150.0]
        DisturbanceEventSchema(
            event_id="EVT002",
            event_type=EventType.MACHINE_FAILURE,
            event_time=90.0,
            payload=MachineFailurePayloadSchema(
                machine_id="M002",
                down_start=90.0,
                down_end=150.0,
                reason="spindle_overheat",
            ).model_dump(mode="json"),
            status=EventStatus.PENDING,
        ),
        # 示例事件 3：t=105.0 物料 MAT001 突报 25 单位短缺，并于 t=145.0 紧急补货 35 单位
        DisturbanceEventSchema(
            event_id="EVT003",
            event_type=EventType.MATERIAL_SHORTAGE,
            event_time=105.0,
            payload=MaterialShortagePayloadSchema(
                material_id="MAT001",
                shortage_qty=25.0,
                restock_time=145.0,
                restock_qty=35.0,
            ).model_dump(mode="json"),
            status=EventStatus.PENDING,
        ),
    ]

    # 步骤 4：打包为标准 BenchmarkCaseSchema 返回
    return BenchmarkCaseSchema(
        case_name="T21_BENCHMARK_CASE",
        seed=seed,
        orders=orders,
        resources=ResourceSnapshotSchema(
            current_time=0.0,
            machines=machines,
            process_routes=process_routes,
            changeover_rules=changeover_rules,
            materials=materials,
            workers=workers,
        ),
        sample_events=sample_events,
    )


def save_benchmark_case(case: BenchmarkCaseSchema, output_path: Path) -> Path:
    """将生成好的 `BenchmarkCaseSchema` 格式化写入磁盘 JSON 文件（自动创建缺失父目录）。

    【调用方】本文件 `main()` 与 `init_database.load_or_create_benchmark`。
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(case.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return output_path


def main() -> None:
    """命令行入口函数：支持自定义 `--seed`、`--orders` 与 `--output` 刷新基准测试集 JSON。

    【使用示例】在仓库根目录运行：`python scripts/generate_data.py`。
    """
    parser = argparse.ArgumentParser(description="生成 T21 固定基准算例 JSON")
    parser.add_argument("--seed", type=int, default=42, help="随机种子（默认 42）")
    parser.add_argument("--orders", type=int, default=15, help="初始订单数（默认 15）")
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "data" / "generated" / "benchmark_case.json",
        help="输出 JSON 路径",
    )
    args = parser.parse_args()

    case = generate_benchmark_case(seed=args.seed, order_count=args.orders)
    saved = save_benchmark_case(case, args.output)
    print(
        f"[generate_data] 已生成基准算例: {saved} | "
        f"设备={len(case.resources.machines)}, 工艺步骤={len(case.resources.process_routes)}, "
        f"换型规则={len(case.resources.changeover_rules)}, 物料={len(case.resources.materials)}, "
        f"人员={len(case.resources.workers)}, 订单={len(case.orders)}, 示例事件={len(case.sample_events)}"
    )


if __name__ == "__main__":
    main()
