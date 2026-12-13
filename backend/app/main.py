"""T21 后端 FastAPI 主入口：负责生命周期建表、CORS、统一异常处理与路由自动挂载。

调用方：uvicorn 启动入口（app.main:app）、tests/test_repositories_and_app.py、tests/test_api.py。
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import importlib
import importlib.util
import logging
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.database.session import get_db, init_db
from app.schemas import ApiResponse

logger = logging.getLogger("t21.app")

# 按第 4 章目录规范约定的路由模块白名单，防止误加载非路由文件
API_MODULE_NAMES: tuple[str, ...] = (
    "health",
    "orders",
    "machines",
    "simulation",
    "agents",
    "scheduling",
    "events",
    "experiments",
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """应用启动时确保 SQLite/数据库业务表结构已就绪。"""
    init_db()
    yield


def _register_exception_handlers(app: FastAPI) -> None:
    """统一将全部异常转为标准 ApiResponse JSON，绝不向前端泄露堆栈。"""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        body = ApiResponse[None](code=exc.code, message=exc.message, data=None)
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        body = ApiResponse[None](
            code=exc.status_code * 10,
            message=str(exc.detail),
            data=None,
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = "; ".join(
            f"{'.'.join(str(loc) for loc in err['loc'])}: {err['msg']}"
            for err in exc.errors()
        )
        body = ApiResponse[None](
            code=4220,
            message=f"请求参数校验失败: {errors}",
            data=None,
        )
        return JSONResponse(status_code=422, content=body.model_dump())

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled server error: %s", exc)
        body = ApiResponse[None](code=5000, message="服务器内部错误", data=None)
        return JSONResponse(status_code=500, content=body.model_dump())


def _auto_mount_api_routers(app: FastAPI) -> set[str]:
    """动态检测并挂载 app.api.<name>.router，避免多人修改 main.py 产生合并冲突。"""
    mounted: set[str] = set()
    for module_name in API_MODULE_NAMES:
        full_name = f"app.api.{module_name}"
        if importlib.util.find_spec(full_name) is None:
            continue
        mod = importlib.import_module(full_name)
        router = getattr(mod, "router", None)
        if not isinstance(router, APIRouter):
            continue

        if router.prefix.startswith("/api/v1") or router.prefix.startswith("/ws"):
            app.include_router(router)
        else:
            app.include_router(router, prefix="/api/v1")

        # 若模块额外导出了独立 ws_router（例如 simulation.py 的 /ws/simulation），直接挂载
        ws_router = getattr(mod, "ws_router", None)
        if isinstance(ws_router, APIRouter):
            app.include_router(ws_router)
        mounted.add(module_name)
    return mounted


def create_app() -> FastAPI:
    """创建并配置 FastAPI 应用实例。"""
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        description="数字孪生驱动的产线多智能体调度系统后端 API",
        version="1.1.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    _register_exception_handlers(app)
    mounted = _auto_mount_api_routers(app)

    @app.get("/", response_model=ApiResponse[dict], tags=["root"])
    def root() -> ApiResponse[dict]:
        """根路径状态概览。"""
        return ApiResponse(
            code=0,
            message="success",
            data={
                "app": settings.APP_NAME,
                "env": settings.APP_ENV,
                "docs": "/docs",
                "mounted_routers": sorted(mounted),
            },
        )

    if "health" not in mounted:
        @app.get("/api/v1/health", response_model=ApiResponse[dict], tags=["health"])
        def health_check(db: Session = Depends(get_db)) -> ApiResponse[dict]:
            """默认健康检查接口：验证数据库连通性与表数量。"""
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

    return app


app: FastAPI = create_app()
