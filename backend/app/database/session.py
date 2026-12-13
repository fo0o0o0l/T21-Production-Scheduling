"""SQLAlchemy 数据库连接引擎、会话工厂、FastAPI 依赖注入与建表工具模块。

【模块定位】
- 本文件是整个后端唯一负责建立数据库连接（SQLite / MySQL）的底座模块。
- 上游依赖：`app/core/config.py`（读取并解析 `DATABASE_URL`）、`app/models/__init__.py`（提供包含全部 15 张表元数据的 `Base`）。
- 下游调用方：
  1. `app/main.py`：应用启动时调用 `init_db()` 自动建表，API 路由通过 `Depends(get_db)` 获取独立会话；
  2. `scripts/init_database.py`：命令行初始化并灌入基准数据时调用 `init_db(..., reset=True)`；
  3. 单元测试：`tests/` 可调用 `build_engine("sqlite:///:memory:")` 创建内存隔离库。
"""

from collections.abc import Generator
from pathlib import Path
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from app.core.config import get_settings
from app.models import Base


def build_engine(database_url: str | None = None) -> Engine:
    """构建并配置 SQLAlchemy `Engine` 实例。

    【参数】database_url：可选连接串；传 `None` 时自动读取 `Settings.resolved_database_url`。
    【调用方】本文件模块初始化全局 `engine`；以及单元测试中构造独立测试引擎。
    """
    # 步骤 1：解析最终数据库连接串（支持从 .env 读取或由测试显式覆盖）
    url = database_url or get_settings().resolved_database_url
    is_sqlite = url.startswith("sqlite")

    # 步骤 2：配置 SQLite 跨线程访问允许标志
    # 为什么写在这里（高频坑）：
    # FastAPI 的普通同步路由（def endpoint(...)）会被丢进 AnyIO 线程池运行，不同请求可能在不同工作线程执行，
    # 而 Python 标准库 sqlite3 默认禁止“在 A 线程创建的连接被 B 线程使用”（会报错 ProgrammingError）。
    # 设置 check_same_thread=False 允许 SQLAlchemy 连接池在线程池中安全复用连接。
    connect_args = {"check_same_thread": False} if is_sqlite else {}

    # 步骤 3：若使用的是磁盘 SQLite 文件，预先创建父目录（如 E:\T21项目\data\）
    # 为什么写在这里：SQLite 引擎在连接时可以自动新建 .db 文件，但不会自动创建不存在的父目录，
    # 若仓库刚拉下来还没建 data/ 文件夹，直接连接会报错 sqlite3.OperationalError: unable to open database file。
    if is_sqlite and not url.startswith("sqlite:///:memory:"):
        db_path = Path(url.replace("sqlite:///", "", 1))
        db_path.parent.mkdir(parents=True, exist_ok=True)

    # 创建 SQLAlchemy 2.x 风格引擎（echo=False 关闭刷屏 SQL 日志；需要排查慢查询时可临时改为 True）
    eng = create_engine(url, echo=False, future=True, connect_args=connect_args)

    # 步骤 4：注册 SQLite 连接钩子，强制开启外键约束
    # 隐藏规则与坑：SQLite 为了历史兼容性，默认把外键检查关掉（PRAGMA foreign_keys = OFF）！
    # 如果不开启，向 schedule_details 插入不存在的 machine_id 也不会报错，级联删除（ON DELETE CASCADE）也会失效。
    # 因此必须在每次底层的 DBAPI 连接建立时执行 PRAGMA foreign_keys=ON，使 SQLite 行为与 MySQL 一致。
    if is_sqlite:
        @event.listens_for(eng, "connect")
        def _enable_sqlite_foreign_keys(dbapi_conn, _connection_record) -> None:
            """SQLite 连接事件回调：每次底层新建物理连接时开启外键校验。"""
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return eng


# 全局单例数据库引擎与会话工厂
# SessionLocal 参数含义：
# - autocommit=False：必须显式调用 db.commit() 才提交事务，出错可回滚；
# - autoflush=False：防止查询前悄悄自动 flush 引起意外提交或循环冲突；
# - expire_on_commit=False：提交事务后仍可直接读取 ORM 对象字段，避免 detached instance 报错。
engine: Engine = build_engine()
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI `Depends(get_db)` 标准依赖注入生成器，为每个 HTTP 请求分配独立数据库会话。

    【调用方】全部后端 API 路由（`app/main.py`、后续各业务路由及测试 override）。
    【执行流程】
    1. 请求进入路由前执行到 `yield db`，把一个全新 `Session` 注入接口函数；
    2. 路由函数执行完毕（无论是正常 return 还是抛出异常）后，都会进入 `finally` 块；
    3. `db.close()` 确保连接被及时归还给连接池，绝不会发生数据库连接泄漏。
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(target_engine: Engine | None = None, reset: bool = False) -> None:
    """根据 `app/models` 中注册的 ORM 元数据在数据库中创建全部 15 张表。

    【调用方】`app/main.py` 启动生命周期钩子（`reset=False`，幂等建表）与 `scripts/init_database.py`（支持 `--reset` 重建）。
    【参数说明】
    - target_engine：可选指定引擎，不传则使用全局 `engine`；
    - reset：为 True 时会先 `drop_all` 删除全部旧表再重建（危险操作，仅限初始化脚本显式触发，正常启动务必保持 False）。
    【为什么能建出全部 15 张表？】
    因为顶部 `from app.models import Base` 触发了 `models/__init__.py` 导入全部分表 ORM 类，
    这些类才会注册到 `Base.metadata` 中；如果某张表忘了在 `models/__init__.py` 导入，这里就会漏建！
    """
    eng = target_engine or engine
    if reset:
        Base.metadata.drop_all(bind=eng)
    # create_all 自带 checkfirst=True，表已存在时自动跳过，可安全重复调用
    Base.metadata.create_all(bind=eng)
