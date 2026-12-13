"""T21 SQLite 数据库初始化脚本：创建 15 张表并幂等写入基准算例。

调用方：手动命令行初始化、backend/tests/test_core_contracts.py 等测试脚本。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = PROJECT_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
if str(PROJECT_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

from app.core.config import get_settings
from app.database.session import engine, init_db
from app.models import (
    ChangeoverRuleModel,
    MachineModel,
    MachineProcessModel,
    MaterialArrivalModel,
    MaterialModel,
    OrderModel,
    ProcessModel,
    ProductRouteModel,
    WorkerModel,
)
from app.schemas import BenchmarkCaseSchema
from generate_data import generate_benchmark_case, save_benchmark_case


def load_or_create_benchmark(benchmark_path: Path) -> BenchmarkCaseSchema:
    """加载基准算例 JSON（若文件缺失则自动按 seed=42 生成）；给本脚本 main() 调用。"""
    if benchmark_path.exists():
        raw = json.loads(benchmark_path.read_text(encoding="utf-8"))
        return BenchmarkCaseSchema.model_validate(raw)
    case = generate_benchmark_case(seed=42)
    save_benchmark_case(case, benchmark_path)
    return case


def seed_benchmark_data(session: Session, case: BenchmarkCaseSchema) -> None:
    """将基准算例幂等写入 SQLite（先父表后子表 + flush 防外键约束报错）；给 main() 与全部测试初始化库使用。"""
    # 1. 基础工序字典
    process_names: dict[str, str] = {}
    for step in case.resources.process_routes:
        process_names[step.process_id] = step.process_name
    for proc_id, proc_name in sorted(process_names.items()):
        if not session.query(ProcessModel).filter_by(process_id=proc_id).first():
            session.add(ProcessModel(process_id=proc_id, process_name=proc_name))
    session.flush()

    # 2. 设备及设备-工序工时映射
    for m in case.resources.machines:
        if not session.query(MachineModel).filter_by(machine_id=m.machine_id).first():
            session.add(
                MachineModel(
                    machine_id=m.machine_id,
                    machine_type=m.machine_type,
                    status=m.status.value,
                    available_time=m.available_time,
                    current_product_type=m.current_product_type,
                    current_task_id=m.current_task_id,
                    unavailable_windows_json=json.dumps(
                        [w.model_dump(mode="json") for w in m.unavailable_windows],
                        ensure_ascii=False,
                    ),
                )
            )
            session.flush()
        for proc_id in m.process_ids:
            exists_mp = (
                session.query(MachineProcessModel)
                .filter_by(machine_id=m.machine_id, process_id=proc_id)
                .first()
            )
            if not exists_mp:
                session.add(
                    MachineProcessModel(
                        machine_id=m.machine_id,
                        process_id=proc_id,
                        unit_processing_time=m.processing_times[proc_id],
                    )
                )

    # 3. 产品工艺路线
    for step in case.resources.process_routes:
        exists_route = (
            session.query(ProductRouteModel)
            .filter_by(product_type=step.product_type, sequence_no=step.sequence_no)
            .first()
        )
        if not exists_route:
            session.add(
                ProductRouteModel(
                    product_type=step.product_type,
                    sequence_no=step.sequence_no,
                    process_id=step.process_id,
                    required_skill=step.required_skill,
                    required_workers=step.required_workers,
                    material_reqs_json=json.dumps(
                        [r.model_dump(mode="json") for r in step.material_requirements],
                        ensure_ascii=False,
                    ),
                )
            )

    # 4. 序列相关换型规则
    for rule in case.resources.changeover_rules:
        exists_rule = (
            session.query(ChangeoverRuleModel)
            .filter_by(from_product=rule.from_product, to_product=rule.to_product)
            .first()
        )
        if not exists_rule:
            session.add(
                ChangeoverRuleModel(
                    from_product=rule.from_product,
                    to_product=rule.to_product,
                    setup_time=rule.setup_time,
                )
            )

    # 5. 物料与补货计划
    for mat in case.resources.materials:
        if not session.query(MaterialModel).filter_by(material_id=mat.material_id).first():
            session.add(
                MaterialModel(
                    material_id=mat.material_id,
                    material_name=mat.material_name,
                    stock_quantity=mat.stock_quantity,
                )
            )
            session.flush()
            for arr in mat.replenishments:
                session.add(
                    MaterialArrivalModel(
                        material_id=mat.material_id,
                        arrival_time=arr.arrival_time,
                        quantity=arr.quantity,
                    )
                )

    # 6. 人员
    for w in case.resources.workers:
        if not session.query(WorkerModel).filter_by(worker_id=w.worker_id).first():
            session.add(
                WorkerModel(
                    worker_id=w.worker_id,
                    worker_name=w.worker_name,
                    skill_types_json=json.dumps(w.skill_types, ensure_ascii=False),
                    status=w.status.value,
                    available_time=w.available_time,
                )
            )

    # 7. 初始订单
    for o in case.orders:
        if not session.query(OrderModel).filter_by(order_id=o.order_id).first():
            session.add(
                OrderModel(
                    order_id=o.order_id,
                    product_type=o.product_type,
                    quantity=o.quantity,
                    priority=o.priority,
                    release_time=o.release_time,
                    due_time=o.due_time,
                    status=o.status.value,
                )
            )

    session.commit()


def main() -> None:
    """命令行入口：建齐 15 张表、写入基准算例并打印各表行数；供组员本地环境初始化运行。"""
    parser = argparse.ArgumentParser(description="初始化 T21 SQLite 数据库并写入基准算例")
    parser.add_argument("--reset", action="store_true", help="清空并重建全部表")
    parser.add_argument(
        "--benchmark",
        type=Path,
        default=PROJECT_ROOT / "data" / "generated" / "benchmark_case.json",
        help="基准算例 JSON 文件路径",
    )
    args = parser.parse_args()

    init_db(target_engine=engine, reset=args.reset)
    case = load_or_create_benchmark(args.benchmark)

    with Session(engine) as session:
        seed_benchmark_data(session, case)
        table_names = sorted(inspect(engine).get_table_names())
        counts = {
            tbl: session.execute(text(f"SELECT COUNT(*) FROM {tbl}")).scalar_one()
            for tbl in table_names
        }

    print(f"[init_database] 数据库 URL: {get_settings().resolved_database_url}")
    print(f"[init_database] 已创建业务表数量: {len(table_names)}")
    for tbl, cnt in counts.items():
        print(f"  - {tbl}: {cnt} 行")


if __name__ == "__main__":
    main()
