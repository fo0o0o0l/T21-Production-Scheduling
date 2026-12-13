"""SQLAlchemy 2.x 声明式基类（`Base`）与通用审计时间戳混入（`TimestampMixin`）。

【模块定位】
- 本文件被 `backend/app/models/` 下所有 10 个业务模型文件继承，处于 ORM 模型层最顶端。
- 调用方：`backend/app/models/*.py`、`backend/app/database/session.py`。
"""

from datetime import datetime, timezone
from sqlalchemy import DateTime
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    """获取带 UTC 时区信息的当前墙钟时间。

    【为什么不用 `datetime.utcnow`？】
    Python 3.12+ 起 `datetime.utcnow()` 已被正式弃用（会产生 DeprecationWarning）且返回不带时区的 naive datetime；
    在 Python 3.13 环境下使用 `datetime.now(timezone.utc)` 是官方推荐写法，确保审计时间戳零警告。
    【调用方】本文件 `TimestampMixin.created_at` 与 `updated_at` 的 `default`/`onupdate` 回调。
    """
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """全系统 SQLAlchemy 2.x 声明式 ORM 基类。

    【给谁用】全部 15 张数据库表模型均需继承此类，所有表结构统一收集在 `Base.metadata` 中，
    供 `session.py` 的 `init_db()` 一次性建表或清库重建。
    """


class TimestampMixin:
    """通用创建/更新时间审计字段混入类（Mixin）。

    【注意区分两套时间概念】
    这里的 `created_at` / `updated_at` 记录的是**现实世界数据写入数据库的时间戳**（用于数据审计与排查），
    而订单交期、工序开始/结束、仿真时钟使用的是**仿真分钟数（Float，如 `0.0`, `120.0`）**，二者不要混淆。
    【多继承顺序坑】
    子表定义必须写成 `class OrderModel(TimestampMixin, Base):`，即 Mixin 在前、`Base` 在后。
    """

    # 记录初次 INSERT 写入数据库时的 UTC 时间（传入函数引用 utc_now 而非 utc_now()，否则所有行都会共用模块加载时刻！）
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        nullable=False,
    )
    # 每次 ORM 对象触发 UPDATE 提交时自动刷新为最新 UTC 时间
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=utc_now,
        onupdate=utc_now,
        nullable=False,
    )
