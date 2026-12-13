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
    """FastAPI 生命周期钩子：服务启动时自动建齐 15 张表；由 create_app() 注册并在 uvicorn 启动时触发。"""
    init_db()
    yield


def _register_exception_handlers(app: FastAPI) -> None:
    """注册 4 类全局异常处理器（统一转为 ApiResponse JSON 防泄露堆栈）；由 create_app() 调用。"""

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        """拦截业务主动抛出的 AppError，按定义状态码与错误码返回前端。"""
        body = ApiResponse[None](code=exc.code, message=exc.message, data=None)
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        """拦截路由 404/405 等框架 HTTP 异常，统一包装为 ApiResponse。"""
        body = ApiResponse[None](
            code=exc.status_code * 10,
            message=str(exc.detail),
            data=None,
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        """拦截 Pydantic 请求体/查询参数校验失败错误，拼接可读字段提示返回 422。"""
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
        """兜底未捕获服务端异常，仅在后台日志记录堆栈，对前端隐藏内部细节。"""
        logger.exception("Unhandled server error: %s", exc)
        body = ApiResponse[None](code=5000, message="服务器内部错误", data=None)
        return JSONResponse(status_code=500, content=body.model_dump())


def _auto_mount_api_routers(app: FastAPI) -> set[str]:
    """按白名单动态挂载 app/api/*.py 路由；由 create_app() 调用，避免 C/E 改同一文件产生 Git 冲突。"""
    mounted: set[str] = set()
    for module_name in API_MODULE_NAMES:
        full_name = f"app.api.{module_name}"
        if importlib.util.find_spec(full_name) is None:
            continue
        mod = importlib.import_module(full_name)
        router = getattr(mod, "router", None)
        if not isinstance(router, APIRouter):
            continue

        # 若模块路由未自带 /api/v1 或 /ws 前缀，自动补全 /api/v1
        if router.prefix.startswith("/api/v1") or router.prefix.startswith("/ws"):
            app.include_router(router)
        else:
            app.include_router(router, prefix="/api/v1")

        # ws_router 与 HTTP router 分离导出，保证 /ws/simulation 挂载在根路径而不被加上 /api/v1 前缀
        ws_router = getattr(mod, "ws_router", None)
        if isinstance(ws_router, APIRouter):
            app.include_router(ws_router)
        mounted.add(module_name)
    return mounted


def create_app() -> FastAPI:
    """FastAPI 应用工厂：组装中间件、异常处理器与路由；供本文件初始化 app 及测试文件独立构造实例。"""
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        description="数字孪生驱动的产线多智能体调度系统后端 API",
        version="1.1.0",
        lifespan=lifespan,
    )

    # 放行本地 Vue 3 开发服务器（5173/3000 端口）跨域访问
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
        """根路径状态概览接口，供联调自检已挂载路由列表。"""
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
            """内置健康检查接口（在未单独建 api/health.py 时生效）：验证数据库连通与 15 张表是否就绪。"""
            db.execute(text("SELECT 1"))
            # 使用当前会话连接而非 engine 检查表名，兼容测试里的跨线程内存 SQLite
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
