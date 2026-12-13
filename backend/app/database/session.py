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
    """构建 SQLAlchemy 数据库引擎；供本文件初始化全局 engine，也可在测试中传入独立 URL。"""
    url = database_url or get_settings().resolved_database_url
    is_sqlite = url.startswith("sqlite")
    # FastAPI 同步接口会在 AnyIO 线程池执行，SQLite 必须关闭同线程限制才能跨线程复用
    connect_args = {"check_same_thread": False} if is_sqlite else {}

    # SQLite 不会自动创建缺失的父文件夹，提前建好 data/ 目录防报 unable to open database file
    if is_sqlite and not url.startswith("sqlite:///:memory:"):
        db_path = Path(url.replace("sqlite:///", "", 1))
        db_path.parent.mkdir(parents=True, exist_ok=True)

    eng = create_engine(url, echo=False, future=True, connect_args=connect_args)

    if is_sqlite:
        @event.listens_for(eng, "connect")
        def _enable_sqlite_foreign_keys(dbapi_conn, _connection_record) -> None:
            """每次新建 SQLite 连接时强制开启外键约束（SQLite 默认关闭 PRAGMA foreign_keys）。"""
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return eng


engine: Engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI Depends(get_db) 依赖注入器，供全部 API 路由按请求自动获取并安全关闭会话。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(target_engine: Engine | None = None, reset: bool = False) -> None:
    """根据 models/ 元数据创建全部 15 张表；供 main.py 启动 lifespan 与 scripts/init_database.py 调用。"""
    eng = target_engine or engine
    if reset:
        Base.metadata.drop_all(bind=eng)
    Base.metadata.create_all(bind=eng)
