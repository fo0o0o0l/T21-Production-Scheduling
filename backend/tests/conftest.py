"""全局 pytest 公共夹具，供全组 5 位成员单元测试与集成测试直接复用。"""

from __future__ import annotations

import json
import sys
from collections.abc import Generator
from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from app.models import Base
from app.schemas import BenchmarkCaseSchema
from generate_data import generate_benchmark_case


@pytest.fixture(scope="session")
def benchmark_case() -> BenchmarkCaseSchema:
    """返回统一基准算例（优先读取 data/generated/benchmark_case.json）。"""
    json_path = PROJECT_ROOT / "data" / "generated" / "benchmark_case.json"
    if json_path.exists():
        return BenchmarkCaseSchema.model_validate(json.loads(json_path.read_text(encoding="utf-8")))
    return generate_benchmark_case(seed=42)


@pytest.fixture()
def db_session() -> Generator[Session, None, None]:
    """提供隔离的内存 SQLite 数据库会话，测试结束后自动清理。"""
    mem_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=mem_engine)
    TestingSession = sessionmaker(bind=mem_engine, autocommit=False, autoflush=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        mem_engine.dispose()
