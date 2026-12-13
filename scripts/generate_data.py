"""T21 固定基准算例生成器：生成 8 设备/3 工序/4 产品/15 订单及示例扰动 JSON。

调用方：手动命令行运行、scripts/init_database.py、backend/tests/conftest.py。
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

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
    """构造 8 台存在并行柔性替代（M003/M006 跨工序）与加工速度差异的设备；给 generate_benchmark_case 调用。"""
    return [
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
    """构造 4 种产品（A/B/C/D）的 3 道工序工艺路线（含工序顺序差异、技能与物料 BOM）；给 generate_benchmark_case 调用。"""
    route_configs = {
        "A": [("P001", "精密机加工", "SKILL_CNC", "MAT001", 1.0), ("P002", "焊接热处理", "SKILL_WELD", "MAT002", 1.0), ("P003", "总装检测", "SKILL_ASSEMBLY", "MAT003", 1.0)],
        "B": [("P001", "精密机加工", "SKILL_CNC", "MAT001", 1.2), ("P002", "焊接热处理", "SKILL_WELD", "MAT002", 0.8), ("P003", "总装检测", "SKILL_ASSEMBLY", "MAT003", 1.0)],
        "C": [("P001", "精密机加工", "SKILL_CNC", "MAT001", 0.8), ("P003", "总装检测", "SKILL_ASSEMBLY", "MAT003", 1.2), ("P002", "焊接热处理", "SKILL_WELD", "MAT002", 1.0)],
        "D": [("P002", "焊接热处理", "SKILL_WELD", "MAT002", 1.2), ("P001", "精密机加工", "SKILL_CNC", "MAT001", 1.0), ("P003", "总装检测", "SKILL_ASSEMBLY", "MAT003", 1.0)],
    }
    steps: list[ProcessStepSchema] = []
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
    """构造 4x4 非对称换型矩阵（同产品 0，跨产品 10~24 分钟，促使算法合批降换型）；给 generate_benchmark_case 调用。"""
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
    """构造 3 种物料及分批补货窗（前期微紧、总供给冗余，确保真实触发物料约束且算例可行）；给 generate_benchmark_case 调用。"""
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
    """构造 6 名含跨工序多能工的人员资源（确保每类技能至少有 2 名候选人）；给 generate_benchmark_case 调用。"""
    return [
        WorkerSchema(worker_id="W001", worker_name="张工", skill_types=["SKILL_CNC"], status=WorkerStatus.IDLE),
        WorkerSchema(worker_id="W002", worker_name="李工", skill_types=["SKILL_CNC", "SKILL_WELD"], status=WorkerStatus.IDLE),
        WorkerSchema(worker_id="W003", worker_name="王工", skill_types=["SKILL_WELD"], status=WorkerStatus.IDLE),
        WorkerSchema(worker_id="W004", worker_name="赵工", skill_types=["SKILL_WELD", "SKILL_ASSEMBLY"], status=WorkerStatus.IDLE),
        WorkerSchema(worker_id="W005", worker_name="陈工", skill_types=["SKILL_ASSEMBLY"], status=WorkerStatus.IDLE),
        WorkerSchema(worker_id="W006", worker_name="周工", skill_types=["SKILL_CNC", "SKILL_ASSEMBLY"], status=WorkerStatus.IDLE),
    ]


def generate_benchmark_case(seed: int = 42, order_count: int = 15) -> BenchmarkCaseSchema:
    """按固定种子生成完整基准算例（含 3 类标准示例扰动）；给 main()、init_database.py 与 pytest 夹具调用。"""
    rng = random.Random(seed)
    machines = build_machines()
    process_routes = build_process_routes()
    changeover_rules = build_changeover_rules()
    materials = build_materials()
    workers = build_workers()

    product_types = ["A", "B", "C", "D"]
    orders: list[OrderSchema] = []
    # 平均单件 3 道工序总工时约 7.2 分钟；控制交期紧度使产线处于 75%~88% 高竞争负荷
    for idx in range(1, order_count + 1):
        product = product_types[(idx - 1) % len(product_types)]
        quantity = rng.randint(6, 14)
        priority = rng.choices([1, 2, 3], weights=[0.5, 0.35, 0.15], k=1)[0]
        release_time = round(float((idx - 1) // 3 * 12 + rng.randint(0, 8)), 1)
        min_proc_total = quantity * 7.2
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
        DisturbanceEventSchema(
            event_id="EVT001",
            event_type=EventType.NEW_ORDER,
            event_time=75.0,
            payload=NewOrderPayloadSchema(order=rush_order).model_dump(mode="json"),
            status=EventStatus.PENDING,
        ),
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
    """将基准算例写入 JSON 文件（自动创建父目录）；给 main() 与 init_database.load_or_create_benchmark 调用。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(case.model_dump(mode="json"), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return output_path


def main() -> None:
    """命令行入口：解析参数并输出 data/generated/benchmark_case.json；供成员 A 手动刷新固定测试集使用。"""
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
