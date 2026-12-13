"""SQLAlchemy 2.x 声明式基类与通用时间戳混入。

调用方：backend/app/models/*.py、backend/app/database/session.py。
"""

from datetime import datetime, timezone
from sqlalchemy import DateTime
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    """返回带 UTC 时区信息的当前时间（兼容 Python 3.13，避免 utcnow 弃用告警）。"""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """全系统 ORM 模型基类。"""


class TimestampMixin:
    """为业务表统一提供真实入库创建时间与更新时间。"""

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
