"""项目统一业务异常定义。

所有 Service、Repository 与 API 层抛出的可控业务错误均应继承自 AppError，
由 FastAPI 全局异常处理器统一转换为标准 ApiResponse JSON，严禁向外泄露堆栈。
"""


class AppError(Exception):
    """可控业务异常基类。"""

    def __init__(
        self,
        message: str,
        *,
        code: int = 4000,
        status_code: int = 400,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class NotFoundError(AppError):
    """目标业务资源不存在。"""

    def __init__(self, message: str = "资源不存在", *, code: int = 4040) -> None:
        super().__init__(message, code=code, status_code=404)


class ConflictError(AppError):
    """资源唯一性冲突或状态冲突。"""

    def __init__(self, message: str = "资源冲突", *, code: int = 4090) -> None:
        super().__init__(message, code=code, status_code=409)


class BusinessValidationError(AppError):
    """业务规则校验不通过。"""

    def __init__(self, message: str = "业务校验失败", *, code: int = 4221) -> None:
        super().__init__(message, code=code, status_code=422)
