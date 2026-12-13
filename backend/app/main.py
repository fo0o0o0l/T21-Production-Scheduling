"""T21 数字孪生产线调度系统 —— FastAPI 后端总入口模块。

【模块核心职责】
1. `lifespan` 启动生命周期：在 ASGI 服务器就绪前幂等执行 `init_db()` 确保 15 张表存在；
2. CORS 跨域配置：允许本地 Vue 3 前端（Vite 5173 端口等）直接联调后端 HTTP 与 WebSocket；
3. 全局异常统一收口：将 `AppError`、FastAPI HTTP 异常、Pydantic 422 校验错误及未知 500 全部转换为统一的 `ApiResponse` JSON；
4. 路由器自动扫描挂载：按 `API_MODULE_NAMES` 白名单自动导入并注册各组员写的 HTTP `router` 与 WebSocket `ws_router`，
   使得多人（C 与 E）各自在独立文件编写路由时**完全不需要修改 `main.py`**，彻底杜绝 Git 合并冲突！

【重要运行提示 — 踩坑指南】
启动命令必须在 `E:\T21项目\backend` 目录下执行 `uvicorn app.main:app --reload`，
不能在仓库根目录直接跑，否则 Python 找不到 `app` 顶层包（`ModuleNotFoundError: No module named 'app'`）。

【调用方】`uvicorn app.main:app` 启动脚本、`tests/test_repositories_and_app.py`、`tests/test_api.py`。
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

# =====================================================================
# 允许自动扫描挂载的 API 模块白名单（位于 backend/app/api/<name>.py）
# 为什么用显式白名单而不是遍历目录所有 .py 文件？
# 因为 backend/app/api/ 下存在内部辅助模块（例如 _runtime_bridge.py），用白名单能精准控制对外暴露的路由，
# 同时未开发完的文件（如尚未创建的 orders.py / machines.py）会被安全跳过不报错。
# =====================================================================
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
    """FastAPI 应用生命周期管理器（替代已弃用的 `@app.on_event("startup")`）。

    【执行时机】Uvicorn 启动时先运行 `yield` 之前的代码（初始化建表），随后正式对外接收请求。
    """
    # 幂等创建缺失的数据库表（reset=False，不会清空已有业务数据）
    init_db()
    yield


def _register_exception_handlers(app: FastAPI) -> None:
    """为 FastAPI 实例集中注册四类全局异常拦截器。

    【设计目标】无论系统哪个角落抛出错误，前端收到的响应体结构永远保持为
    `{"code": <非0整数>, "message": "<中文错误提示>", "data": null}`，让前端 `http.js` 能统一弹窗提示。
    【调用方】本文件 `create_app()`。
    """

    @app.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        """拦截主动抛出的可控业务异常（NotFoundError / ConflictError / BusinessValidationError）。"""
        body = ApiResponse[None](code=exc.code, message=exc.message, data=None)
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        """拦截框架自带的 HTTP 异常（例如访问不存在的路径报 404、方法不对报 405），避免吐出 Starlette 默认格式。"""
        body = ApiResponse[None](
            code=exc.status_code * 10,
            message=str(exc.detail),
            data=None,
        )
        return JSONResponse(status_code=exc.status_code, content=body.model_dump())

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        """拦截 FastAPI + Pydantic 对前端入参的字段格式校验错误，把嵌套 error 列表拼接成一行可读提示。"""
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
        """兜底拦截所有未预料的代码 Bug 异常：后端打完整 Traceback 日志排查，前端仅返回安全提示防泄露路径/密码。"""
        logger.exception("Unhandled server error: %s", exc)
        body = ApiResponse[None](code=5000, message="服务器内部错误", data=None)
        return JSONResponse(status_code=500, content=body.model_dump())


def _auto_mount_api_routers(app: FastAPI) -> set[str]:
    """按白名单逐个探测并动态挂载 `app/api/*.py` 里的路由。

    【调用方】本文件 `create_app()`。
    【返回值】已成功加载并挂载的模块名集合（例如 `{"simulation", "scheduling", "events", "experiments"}`）。
    【双路由挂载机制（避坑重点）】
    1. 每个模块导出的 `router`（HTTP 业务路由）：若尚未以 `/api/v1` 或 `/ws` 开头，则自动挂载到 `/api/v1` 前缀下；
    2. 每个模块可选导出的 `ws_router`（WebSocket 路由，如 `simulation.py` 中的 `/ws/simulation`）：
       单独直接挂载到根路径，避免被错误加上 `/api/v1/ws/simulation` 前缀导致前端连不上！
    """
    mounted: set[str] = set()
    for module_name in API_MODULE_NAMES:
        full_name = f"app.api.{module_name}"
        # 步骤 1：先用 find_spec 检查模块文件是否存在；未创建模块直接跳过，不影响系统启动
        if importlib.util.find_spec(full_name) is None:
            continue

        # 步骤 2：导入模块并检查是否定义了标准 APIRouter 对象 `router`
        mod = importlib.import_module(full_name)
        router = getattr(mod, "router", None)
        if not isinstance(router, APIRouter):
            continue

        # 步骤 3：根据前缀约定统一挂载 HTTP 路由（避免重复拼两次 /api/v1）
        if router.prefix.startswith("/api/v1") or router.prefix.startswith("/ws"):
            app.include_router(router)
        else:
            app.include_router(router, prefix="/api/v1")

        # 步骤 4：如果该模块额外导出了无前缀的 ws_router，直接按根路径挂载
        ws_router = getattr(mod, "ws_router", None)
        if isinstance(ws_router, APIRouter):
            app.include_router(ws_router)

        mounted.add(module_name)
    return mounted


def create_app() -> FastAPI:
    """FastAPI 应用工厂函数：组装全部中间件、异常拦截器、业务路由与默认健康检查接口。

    【为什么用工厂函数 `create_app()`？】
    除了底部给 `uvicorn` 暴露全局变量 `app` 之外，单元测试也可以通过调用 `create_app()` 干净地创建多个独立应用实例。
    """
    # 步骤 1：加载全局配置并实例化 FastAPI 对象
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        description="数字孪生驱动的产线多智能体调度系统后端 API",
        version="1.1.0",
        lifespan=lifespan,
    )

    # 步骤 2：注册 CORS 跨域资源共享中间件（允许本地前端开发服务器 Vite/Node 跨域请求与携带凭证）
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

    # 步骤 3：挂载全局异常拦截器与白名单路由
    _register_exception_handlers(app)
    mounted = _auto_mount_api_routers(app)

    # 步骤 4：注册根路径自检端点，方便快速查看服务名称与已成功挂载了哪些组员的路由模块
    @app.get("/", response_model=ApiResponse[dict], tags=["root"])
    def root() -> ApiResponse[dict]:
        """后端根路径服务状态与已挂载路由自检接口。"""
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

    # 步骤 5：若尚未独立编写 app/api/health.py，则自动启用内置 /api/v1/health 数据库探活端点
    if "health" not in mounted:
        @app.get("/api/v1/health", response_model=ApiResponse[dict], tags=["health"])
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

    return app


# 对外暴露给 Uvicorn ASGI 容器启动的默认应用实例（命令：uvicorn app.main:app --reload）
app: FastAPI = create_app()
