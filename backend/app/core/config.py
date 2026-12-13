"""项目全局配置管理：从根目录 .env 加载配置并解析 SQLite 绝对路径。

调用方：app/database/session.py、app/main.py、scripts/init_database.py。
"""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]
BACKEND_DIR: Path = PROJECT_ROOT / "backend"
DATA_DIR: Path = PROJECT_ROOT / "data"


class Settings(BaseSettings):
    """系统运行时配置模型。"""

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
        """解析数据库 URL。

        若为相对路径的 SQLite URL（如 sqlite:///../data/t21_production.db），
        统一以 backend/ 目录为基准转为绝对路径，防止从不同工作目录启动时读写错文件。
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
    """获取缓存的全局配置实例。"""
    return Settings()
