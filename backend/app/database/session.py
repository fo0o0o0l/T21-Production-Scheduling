"""SQLAlchemy 数据库连接引擎、会话工厂与建表工具。

调用方：app/main.py（lifespan 建表与 get_db 注入）、scripts/init_database.py。
"""

from collections.abc import Generator
from pathlib import Path
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from app.core.config import get_settings
from app.models import Base


def build_engine(database_url: str | None = None) -> Engine:
    """根据数据库 URL 构建 SQLAlchemy Engine。"""
    url = database_url or get_settings().resolved_database_url
    is_sqlite = url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}

    if is_sqlite and not url.startswith("sqlite:///:memory:"):
        db_path = Path(url.replace("sqlite:///", "", 1))
        db_path.parent.mkdir(parents=True, exist_ok=True)

    eng = create_engine(url, echo=False, future=True, connect_args=connect_args)

    if is_sqlite:
        @event.listens_for(eng, "connect")
        def _enable_sqlite_foreign_keys(dbapi_conn, _connection_record) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return eng


engine: Engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖注入使用的数据库会话生成器。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(target_engine: Engine | None = None, reset: bool = False) -> None:
    """创建全部业务表；当 reset=True 时先清空重建。"""
    eng = target_engine or engine
    if reset:
        Base.metadata.drop_all(bind=eng)
    Base.metadata.create_all(bind=eng)
