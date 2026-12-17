"""系统健康检查路由（成员 E 负责）。

【模块定位】
从 `app/main.py` 内联健康检查中独立出来的 `/api/v1/health` 探活接口，
用于联调时快速确认 FastAPI 服务与数据库连通性，并统计当前已创建的业务表数量（预期 15 张）。

【调用方】`app/main.py` 白名单自动挂载；前端 `src/api/t21Api.js` 的 `getHealth()`、
`tests/test_api.py` 与 `tests/test_repositories_and_app.py`。
"""

from fastapi import APIRouter, Depends
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session
from app.database.session import get_db
from app.schemas import ApiResponse

router = APIRouter(prefix="/api/v1/health", tags=["health"])


@router.get("", response_model=ApiResponse[dict])
def health_check(db: Session = Depends(get_db)) -> ApiResponse[dict]:
    """系统健康检查接口：执行 `SELECT 1` 验证数据库连通性，并统计当前已创建的业务表数量（预期 15 张）。

    【高频技术坑 — 为什么写 `inspect(db.connection())` 而不是 `inspect(engine)`？】
    在 pytest 使用 `TestClient` 测内存 SQLite（`sqlite:///:memory:` + `StaticPool`）时，测试会覆写 `get_db` 依赖；
    如果这里写死去检查全局默认 `engine`，查到的将是空库或者磁盘库！改为检查注入进来的 `db.connection()`，
    就能同时完美适配生产真实库和测试覆盖的内存隔离库。
    """
    db.execute(text("SELECT 1"))
    conn = db.connection()
    table_names = inspect(conn).get_table_names()
    return ApiResponse(
        code=0,
        message="success",
        data={
            "status": "ok",
            "database_dialect": conn.dialect.name,
            "table_count": len(table_names),
        },
    )
