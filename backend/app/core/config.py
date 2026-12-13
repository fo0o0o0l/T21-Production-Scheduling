"""项目全局配置管理：从根目录 .env 加载配置并解析 SQLite 绝对路径。

调用方：app/database/session.py、app/main.py、scripts/init_database.py。
"""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

# 通过 __file__ 向上回溯 3 级定位仓库根目录，避免依赖当前命令行工作目录
PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]
BACKEND_DIR: Path = PROJECT_ROOT / "backend"
DATA_DIR: Path = PROJECT_ROOT / "data"


class Settings(BaseSettings):
    """系统运行时配置模型（映射根目录 .env 环境变量）。

    给谁用：通过 get_settings() 供 database/session.py 和 main.py 读取。
    """

    APP_NAME: str = "T21-Production-Scheduling"
    APP_ENV: str = "development"
    API_HOST: str = "127.0.0.1"
    API_PORT: int = 8000
    DATABASE_URL: str = "sqlite:///../data/t21_production.db"
    SIMULATION_DEFAULT_SEED: int = 42
    VITE_API_BASE_URL: str = "http://127.0.0.1:8000/api/v1"
    VITE_WS_URL: str = "ws://127.0.0.1:8000/ws/simulation"

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def resolved_database_url(self) -> str:
        """把相对路径 SQLite URL 解析成绝对路径，供 database/session.py 建引擎使用。

        为什么这么写：不管从仓库根目录跑脚本还是从 backend/ 启动 uvicorn，都指向同一个 data/t21_production.db。
        """
        prefix = "sqlite:///"
        if self.DATABASE_URL.startswith(prefix) and not self.DATABASE_URL.startswith("sqlite:///:memory:"):
            raw_path = self.DATABASE_URL[len(prefix):]
            path_obj = Path(raw_path)
            if not path_obj.is_absolute():
                abs_path = (BACKEND_DIR / path_obj).resolve()
                return f"sqlite:///{abs_path.as_posix()}"
        return self.DATABASE_URL


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """返回全局单例配置对象（lru_cache 防止重复读取磁盘 .env）；供 session.py 与 main.py 调用。"""
    return Settings()
