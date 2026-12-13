"""SQLAlchemy 2.x 声明式基类与通用时间戳混入。

调用方：backend/app/models/*.py、backend/app/database/session.py。
"""

from datetime import datetime, timezone
from sqlalchemy import DateTime
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    """返回带 UTC 时区的当前时间（兼容 Python 3.13，避免 datetime.utcnow 弃用告警）；给 TimestampMixin 默认列调用。"""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """全系统 ORM 模型声明式基类；给所有 15 个模型类继承，并由 session.init_db 统一建表。"""


class TimestampMixin:
    """通用时间戳混入类（自动维护真实入库 created_at 与 updated_at）；给全部业务 ORM 模型继承。"""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )
