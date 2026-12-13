"""算法对比实验结果持久化 ORM 模型（映射数据库 `experiment_results` 表）。

【调用方】`app/database/repositories/experiment_repo.py`。
"""

from sqlalchemy import Boolean, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin


class ExperimentResultModel(TimestampMixin, Base):
    """算法对照实验结果表（`experiment_results`）：存不同随机种子/场景下 FIFO vs GA_CONTRACT_NET 等算法的实验指标。

    【给谁用】`ExperimentRepository.save_record` / `save_records_bulk` / `list_records`、`clear_all`。
    【注意】同一 `experiment_id` 可同时拥有一条 `FIFO` 记录和一条 `GA_CONTRACT_NET` 记录，故 `experiment_id` 仅设索引而不设单列唯一约束。
    """

    __tablename__ = "experiment_results"

    # 自增主键
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 实验组编号（如 `EXP-01`~`EXP-10`，同组不同算法共用同一个编号以便成对对比）
    experiment_id: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    # 实验测试场景标识（如 `baseline`、`machine_failure`、`urgent_order`、`material_shortage`）
    scenario: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    # 本条结果使用的算法名（FIFO / HEURISTIC / GA_CONTRACT_NET / NSGA2）
    algorithm_name: Mapped[str] = mapped_column(String(32), index=True, nullable=False)
    # 实验运行使用的随机种子（保证消融与对比实验可 100% 复现）
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    # 完整 `ExperimentRecordSchema` 序列化后的 JSON（包含 makespan、总延期、设备利用率、求解耗时等指标）
    metrics_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    # 该次实验求解结果是否通过全套 C01~C10 硬约束严格断言
    assert_passed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
