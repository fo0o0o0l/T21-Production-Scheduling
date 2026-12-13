"""项目统一业务异常定义：统一封装可控错误码与 HTTP 状态码。

调用方：app/main.py（异常拦截）、repositories/、services/、api/。
"""


class AppError(Exception):
    """可控业务异常基类（统一转为 ApiResponse JSON 返回前端）；给全部 Service/Repository/API 继承或抛出。"""

    def __init__(
        self,
        message: str,
        *,
        code: int = 4000,
        status_code: int = 400,
    ) -> None:
        """初始化异常描述、业务错误码与对应 HTTP 状态码。"""
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class NotFoundError(AppError):
    """目标业务资源不存在异常（HTTP 404 / code 4040）；给 OrderService 与调度/事件查询路由调用。"""

    def __init__(self, message: str = "资源不存在", *, code: int = 4040) -> None:
        """构造 404 资源不存在异常。"""
        super().__init__(message, code=code, status_code=404)


class ConflictError(AppError):
    """资源唯一性或状态冲突异常（HTTP 409 / code 4090）；给 OrderRepository.create 等防重检查调用。"""

    def __init__(self, message: str = "资源冲突", *, code: int = 4090) -> None:
        """构造 409 冲突异常。"""
        super().__init__(message, code=code, status_code=409)


class BusinessValidationError(AppError):
    """业务规则校验失败异常（HTTP 422 / code 4221）；给 OrderService 与仿真步进时间校验调用。"""

    def __init__(self, message: str = "业务校验失败", *, code: int = 4221) -> None:
        """构造 422 业务规则异常。"""
        super().__init__(message, code=code, status_code=422)
