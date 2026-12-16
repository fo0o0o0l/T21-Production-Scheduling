# -*- coding: utf-8 -*-
"""成员 D —— 批量对照实验运行器（FIFO vs GA，多场景同种子公平对照）。

【模块定位】
按论文实验方法学执行"控制变量法"批量实验：在完全相同的订单/资源副本与随机种子下，
分别运行 FIFO 基线与 GA_CONTRACT_NET 优化方案，统计按期交付率、设备利用率、换型次数、
Makespan 及 GA 相对 FIFO 的提升百分比（%）与百分点差（pp），产出可直接入报告的
ExperimentRecordSchema 记录列表。

【预设场景】baseline（无扰动）、new_order（紧急插单）、machine_failure（设备故障）、
material_shortage（物料短缺）——覆盖任务书要求的三类动态扰动对照。

【依赖边界】只依赖 A 公共契约与本包 algorithms，不依赖 engine/B/C/database。
"""

from __future__ import annotations

import random

from app.algorithms.scheduler import optimize, run_fifo
from app.core.constants import AlgorithmType
from app.schemas import (
    ExperimentRecordSchema,
    OrderSchema,
    ResourceSnapshotSchema,
    TimeWindowSchema,
)

# 预设实验场景：(实验编号, 场景分类, 种子偏移)
DEFAULT_SCENARIOS: list[tuple[str, str, int]] = [
    ("EXP001", "baseline", 0),
    ("EXP002", "baseline", 1),
    ("EXP003", "new_order", 2),
    ("EXP004", "machine_failure", 3),
    ("EXP005", "material_shortage", 4),
]


def _mutate_scenario(
    scenario: str,
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    rng: random.Random,
) -> tuple[list[OrderSchema], ResourceSnapshotSchema]:
    """按场景对订单/资源副本施加一致的扰动（两种算法共用同一副本，保证公平对照）。"""
    o_copy = [o.model_copy(deep=True) for o in orders]
    r_copy = resources.model_copy(deep=True)
    for o in o_copy:
        o.due_time = round(o.due_time * rng.uniform(0.92, 1.05), 1)
    if scenario == "new_order":
        o_copy.append(OrderSchema(
            order_id="O099", product_type="A", quantity=8, priority=3,
            release_time=45.0, due_time=160.0,
        ))
    elif scenario == "machine_failure" and r_copy.machines:
        r_copy.machines[1].unavailable_windows.append(
            TimeWindowSchema(start_time=60.0, end_time=115.0, reason="exp_fault")
        )
    elif scenario == "material_shortage" and r_copy.materials:
        r_copy.materials[0].stock_quantity = max(30.0, r_copy.materials[0].stock_quantity - 30.0)
    return o_copy, r_copy


def _to_record(
    exp_id: str,
    scenario: str,
    algorithm: AlgorithmType,
    seed: int,
    result,
    fifo_obj=None,
) -> ExperimentRecordSchema:
    """把调度结果转换为 ExperimentRecordSchema，并按需计算相对 FIFO 的提升指标。"""
    obj = result.objective_values
    rel = pp = util_rel = None
    if fifo_obj is not None:
        pp = round(obj.on_time_delivery_rate - fifo_obj.on_time_delivery_rate, 2)
        rel = (round(pp / fifo_obj.on_time_delivery_rate * 100.0, 2)
               if fifo_obj.on_time_delivery_rate > 0 else None)
        util_rel = (round((obj.machine_utilization - fifo_obj.machine_utilization)
                          / fifo_obj.machine_utilization * 100.0, 2)
                    if fifo_obj.machine_utilization > 0 else None)
    return ExperimentRecordSchema(
        experiment_id=exp_id,
        scenario=scenario,
        algorithm=algorithm,
        seed=seed,
        order_count=max(1, len({t.order_id for t in result.tasks})),
        on_time_rate=obj.on_time_delivery_rate,
        on_time_rel_vs_fifo=rel,
        on_time_pp_vs_fifo=pp,
        machine_utilization=obj.machine_utilization,
        util_rel_vs_fifo=util_rel,
        changeover_count=obj.changeover_count,
        total_setup_time=obj.total_setup_time,
        makespan=obj.makespan,
        reschedule_seconds=result.runtime_seconds,
        constraint_violations=len(result.violations),
        assert_passed=result.assert_passed,
    )


def run_batch(
    orders: list[OrderSchema],
    resources: ResourceSnapshotSchema,
    seed: int = 42,
    scenarios: list[tuple[str, str, int]] | None = None,
) -> list[ExperimentRecordSchema]:
    """执行批量对照实验，返回每组每算法的 ExperimentRecordSchema 记录列表。

    :param orders: 基准订单集。
    :param resources: 基准资源快照。
    :param seed: 基础随机种子。
    :param scenarios: 可选自定义场景列表，缺省用 DEFAULT_SCENARIOS 五组。
    :return: 实验记录列表（每组含 FIFO 与 GA 两条）。
    """
    scenarios = scenarios or DEFAULT_SCENARIOS
    records: list[ExperimentRecordSchema] = []
    for exp_id, scenario, offset in scenarios:
        exp_seed = seed + offset
        rng = random.Random(exp_seed)
        scenario_orders, scenario_res = _mutate_scenario(scenario, orders, resources, rng)
        fifo = run_fifo(scenario_orders, scenario_res, config={"seed": exp_seed})
        ga = optimize(scenario_orders, scenario_res, config={"seed": exp_seed})
        records.append(_to_record(exp_id, scenario, AlgorithmType.FIFO, exp_seed, fifo))
        records.append(_to_record(exp_id, scenario, AlgorithmType.GA_CONTRACT_NET, exp_seed, ga,
                                  fifo_obj=fifo.objective_values))
    return records
