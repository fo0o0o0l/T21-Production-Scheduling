"""项目统一业务异常定义：统一封装可控错误码与 HTTP 状态码。

调用方：app/main.py（异常拦截）、repositories/、services/、api/。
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
