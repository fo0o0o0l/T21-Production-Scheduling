"""T21 SQLite 数据库建表与基准算例灌库初始化脚本。

【模块定位与作用】
1. 根据 SQLAlchemy ORM 元数据在 `data/t21_production.db` 创建全部 15 张关系表（支持 `--reset` 清库重建）；
2. 从 `data/generated/benchmark_case.json` 读取标准算例（若不存在则调用 `generate_data.py` 自动现成生成），
   按严格的父表->子表外键拓扑顺序幂等灌入数据；
3. 打印出所有表及对应行数，供开发者在启动后端服务前直观核对环境就绪情况。

【调用方】开发者/测试命令行初始化（`python scripts/init_database.py --reset`）、`backend/tests/conftest.py`、其他单元测试文件。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

# =====================================================================
# 路径兼容注入：同时把 backend/（用于导 app.*）和 scripts/（用于导 generate_data）
# 插入 Python 模块搜索路径，确保无论在仓库根目录还是 scripts/ 目录都能一键运行
# =====================================================================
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
    """加载磁盘上的基准算例 JSON；若首次拉库尚无该文件，则按 `seed=42` 自动生成并保存一份。

    【调用方】本脚本 `main()`。
    """
    if benchmark_path.exists():
        raw = json.loads(benchmark_path.read_text(encoding="utf-8"))
        return BenchmarkCaseSchema.model_validate(raw)
    case = generate_benchmark_case(seed=42)
    save_benchmark_case(case, benchmark_path)
    return case


def seed_benchmark_data(session: Session, case: BenchmarkCaseSchema) -> None:
    """将 `BenchmarkCaseSchema` 中的产线配置与初始订单幂等写入数据库。

    【调用方】本脚本 `main()`，以及所有 pytest 单元测试的独立内存库/临时库初始化夹具。
    【核心防坑设计 — 外键插入顺序与 `session.flush()`】
    因为 `database/session.py` 强制开启了 SQLite `PRAGMA foreign_keys=ON`，外键检查非常严格：
    - 必须先写父表 `processes` 并 `flush()`，之后写子表 `machine_processes` 和 `product_routes` 才不会报 FOREIGN KEY constraint failed；
    - 必须先写父表 `machines` 并 `flush()`，再写 `machine_processes`；
    - 必须先写父表 `materials` 并 `flush()`，再写 `material_arrivals`；
    - 每一步都先查重（`.first()`），保证未带 `--reset` 重复运行脚本也不会触发唯一键报错（完全幂等）。
    """
    # 步骤 1：写入基础工序字典表 processes（被后续两张子表引用，故必须排第一）
    process_names: dict[str, str] = {}
    for step in case.resources.process_routes:
        process_names[step.process_id] = step.process_name
    for proc_id, proc_name in sorted(process_names.items()):
        if not session.query(ProcessModel).filter_by(process_id=proc_id).first():
            session.add(ProcessModel(process_id=proc_id, process_name=proc_name))
    # 刷入事务缓冲区，使父表主键在当前会话立刻对外键子表可见
    session.flush()

    # 步骤 2：写入设备主表 machines，再写每台设备对应的工序能力映射表 machine_processes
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

    # 步骤 3：写入产品工艺路线表 product_routes（含人员技能需求与单件物料 BOM JSON）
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

    # 步骤 4：写入 4×4 序列相关换型矩阵规则 changeover_rules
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

    # 步骤 5：写入物料库存主表 materials，flush 后写入在途分批补货计划 material_arrivals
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

    # 步骤 6：写入产线人员资源表 workers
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

    # 步骤 7：写入 15 张初始待排生产订单 orders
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

    # 统一原子提交全部初始基础数据
    session.commit()


def main() -> None:
    """命令行主函数：解析 `--reset` / `--benchmark` 参数，执行建表、灌库与行数字数核对打印。"""
    parser = argparse.ArgumentParser(description="初始化 T21 SQLite 数据库并写入基准算例")
    parser.add_argument("--reset", action="store_true", help="清空并重建全部表")
    parser.add_argument(
        "--benchmark",
        type=Path,
        default=PROJECT_ROOT / "data" / "generated" / "benchmark_case.json",
        help="基准算例 JSON 文件路径",
    )
    args = parser.parse_args()

    # 步骤 1：创建（或重置重建）全部 15 张数据库表
    init_db(target_engine=engine, reset=args.reset)
    # 步骤 2：加载/自动生成 benchmark_case.json
    case = load_or_create_benchmark(args.benchmark)

    # 步骤 3：开启事务写入基准算例并反射查询全库表统计行数
    with Session(engine) as session:
        seed_benchmark_data(session, case)
        table_names = sorted(inspect(engine).get_table_names())
        counts = {
            tbl: session.execute(text(f"SELECT COUNT(*) FROM {tbl}")).scalar_one()
            for tbl in table_names
        }

    # 步骤 4：打印清晰直观的初始化报告
    print(f"[init_database] 数据库 URL: {get_settings().resolved_database_url}")
    print(f"[init_database] 已创建业务表数量: {len(table_names)}")
    for tbl, cnt in counts.items():
        print(f"  - {tbl}: {cnt} 行")


if __name__ == "__main__":
    main()
