"""项目全局配置管理模块：负责从仓库根目录 `.env` 读取环境变量，并把数据库等相对路径统一解析为绝对路径。

【模块定位】
- 处于系统最底层 `core/`，不依赖数据库或业务逻辑，供上层数据库引擎、FastAPI 启动入口与数据脚本读取统一配置。
- 直接调用方：`app/database/session.py`、`app/main.py`、`scripts/init_database.py`、`scripts/generate_data.py`。
"""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# =====================================================================
# 核心目录锚点常量
# 为什么通过 __file__ 定位而不是使用 "./data" 等相对工作目录？
# 高频坑：用户可能在仓库根目录、backend/ 目录、PyCharm 测试运行器或 pytest 中启动程序，
# 不同启动位置的当前工作目录（CWD）不同，直接写相对路径会找不到 .env 或生成多个错位的 .db 文件。
# Path(__file__) = E:\T21项目\backend\app\core\config.py
# .parents[0]=core, [1]=app, [2]=backend, [3]=仓库根目录（E:\T21项目）
# =====================================================================
PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]
BACKEND_DIR: Path = PROJECT_ROOT / "backend"
DATA_DIR: Path = PROJECT_ROOT / "data"


class Settings(BaseSettings):
    """系统运行时配置类（基于 Pydantic Settings 自动映射环境变量与 `.env` 文件）。

    【给谁用】
    - 通过模块底部的 `get_settings()` 获取唯一实例，提供给 `database/session.py` 建库连接与 `main.py` 挂载应用。

    【配置加载优先级】
    1. 操作系统真实环境变量（最高优先级，方便 Docker/线上部署覆盖）；
    2. 仓库根目录下的 `.env` 文件；
    3. 下面各字段声明的默认值（兜底，确保裸拉仓库不配 `.env` 也能本地跑通）。
    """

    # 应用名称，会显示在 FastAPI Swagger 文档标题与 /health 响应中
    APP_NAME: str = "T21-Production-Scheduling"
    # 运行环境标识（development / production / test），可用于区分日志或调试开关
    APP_ENV: str = "development"
    # FastAPI 监听地址与端口（127.0.0.1 仅允许本机访问，局域网联调可改为 0.0.0.0）
    API_HOST: str = "127.0.0.1"
    API_PORT: int = 8000
    # 数据库连接串：默认相对于 backend/ 目录指向 ../data/t21_production.db（即仓库 data/ 目录）
    # 如需切换 MySQL，只需在 .env 改为 mysql+pymysql://...，无需改代码
    DATABASE_URL: str = "sqlite:///../data/t21_production.db"
    # 仿真与基准算例生成默认随机种子（seed=42 保证全组实验与答辩演示结果可 100% 复现）
    SIMULATION_DEFAULT_SEED: int = 42
    # 前端开发/构建期参考的后端 REST 与 WebSocket 基础地址（允许写入同一份 .env 中）
    VITE_API_BASE_URL: str = "http://127.0.0.1:8000/api/v1"
    VITE_WS_URL: str = "ws://127.0.0.1:8000/ws/simulation"

    # Pydantic v2 Settings 配置字典：
    # - env_file: 精确指向上面的 PROJECT_ROOT/.env
    # - extra="ignore": 忽略 .env 中未在此类声明的额外变量，防止无关环境变量导致启动报错
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def resolved_database_url(self) -> str:
        """把配置中的相对路径 SQLite URL 解析成绝对路径连接串。

        【调用方】`app/database/session.py` 创建 SQLAlchemy `engine` 前调用。
        【为什么这么写】
        默认 `DATABASE_URL = "sqlite:///../data/t21_production.db"` 是以 `backend/` 为基准写的相对路径。
        如果用户在仓库根目录运行 `python scripts/init_database.py`，若不解析，SQLite 就会向上跑到仓库外层目录找 `../data`；
        经过本属性锚定 `BACKEND_DIR` 后，无论从哪里执行命令，最终都稳定指向 `<仓库根目录>/data/t21_production.db`。
        【边界处理】
        - 若是内存库 `sqlite:///:memory:`（常用于 pytest 单元测试）或非 SQLite 连接串（如 MySQL），直接原样返回不做路径拼接。
        """
        prefix = "sqlite:///"
        # 仅当它是 SQLite 文件库（非内存库 :memory:）时才检查路径是否为相对路径
        if self.DATABASE_URL.startswith(prefix) and not self.DATABASE_URL.startswith("sqlite:///:memory:"):
            raw_path = self.DATABASE_URL[len(prefix):]
            path_obj = Path(raw_path)
            if not path_obj.is_absolute():
                # 锚定到 BACKEND_DIR 后 resolve() 解析掉 ".."，再用 as_posix() 转为正斜杠格式适配 SQLAlchemy URL
                abs_path = (BACKEND_DIR / path_obj).resolve()
                return f"sqlite:///{abs_path.as_posix()}"
        return self.DATABASE_URL


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """获取全局唯一的配置实例（线程安全的单例缓存）。

    【为什么加 @lru_cache(maxsize=1)】
    防止每次 FastAPI 请求或数据库取会话时都重新读取一次磁盘 `.env` 文件，提升性能并保证运行期配置一致。
    【隐藏坑】若在测试中通过修改环境变量临时切换配置，需记得调用 `get_settings.cache_clear()` 刷新缓存。
    """
    return Settings()
