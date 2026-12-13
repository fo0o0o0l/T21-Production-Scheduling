"""项目统一业务异常体系定义：用于在 Service/Repository/API 层优雅中断流程并输出标准 JSON 错误。

【模块定位与联动机制】
- 本模块只定义异常类，不包含捕获逻辑。
- 在 `app/main.py` 中注册了 `@app.exception_handler(AppError)` 全局处理器：
  当任意接口、服务层或仓储层 `raise` 这些异常时，FastAPI 会自动拦截并转换成统一的
  `ApiResponse(code=exc.code, message=exc.message, data=None)` 格式返回给前端，
  避免后端直接崩溃或返回五花八门的堆栈格式导致前端 `http.js` 解析失败。
- 调用方：`app/main.py`（全局拦截器）、`repositories/`、`services/`、`api/`。
"""


class AppError(Exception):
    """可控业务异常基类。

    【给谁用】所有可预期的业务错误都应继承此类或直接抛出此异常（如资源找不到、重复插入、参数超范围）。
    【设计原因】区分“可预期的业务错误（4xx）”与“程序未捕获 Bug（500）”，便于全局异常处理器分级打日志并返回规范错误码。
    """

    def __init__(
        self,
        message: str,
        *,
        code: int = 4000,
        status_code: int = 400,
    ) -> None:
        """初始化异常信息、业务错误码与 HTTP 状态码。

        参数说明：
        - message: 直接给前端弹窗或调试日志展示的中文错误提示；
        - code: 前后端约定的业务错误码（成功恒为 0，错误为 4xxx/5xxx）；
        - status_code: HTTP 协议状态码（如 400/404/409/422），与业务码解耦以便精细排查。
        """
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class NotFoundError(AppError):
    """目标业务资源不存在异常（固定对应 HTTP 404 / 业务码 4040）。

    【典型场景与调用方】
    - `OrderService` 按 `order_id` 查询、修改、删除订单却在数据库查不到时；
    - 调度或事件路由按 `plan_id` / `machine_id` / `material_id` 检索失败时。
    """

    def __init__(self, message: str = "资源不存在", *, code: int = 4040) -> None:
        """构造 404 资源不存在异常，默认错误提示为 '资源不存在'。"""
        super().__init__(message, code=code, status_code=404)


class ConflictError(AppError):
    """资源唯一性冲突或当前状态不允许操作的异常（固定对应 HTTP 409 / 业务码 4090）。

    【典型场景与调用方】
    - `OrderRepository.create()` 插入与数据库已有主键重复的 `order_id` 时；
    - 尝试重命名/修改处于冲突状态的资源时。
    """

    def __init__(self, message: str = "资源冲突", *, code: int = 4090) -> None:
        """构造 409 冲突异常，默认错误提示为 '资源冲突'。"""
        super().__init__(message, code=code, status_code=409)


class BusinessValidationError(AppError):
    """语义/业务规则校验失败异常（固定对应 HTTP 422 / 业务码 4221）。

    【为什么除了 Pydantic 自带 422 校验还需要这个类？】
    Pydantic 只能校验单条字段格式（如数量 > 0）；而“交期早于到达时间”、“选择的工艺路线在数据库不存在”、
    “当前处于故障停机状态不能执行该步进操作”等需要结合上下文/数据库判断的跨字段业务规则，必须由本异常承载。
    【调用方】`OrderService`、仿真控制与事件注入校验逻辑。
    """

    def __init__(self, message: str = "业务校验失败", *, code: int = 4221) -> None:
        """构造 422 业务规则校验失败异常。"""
        super().__init__(message, code=code, status_code=422)
