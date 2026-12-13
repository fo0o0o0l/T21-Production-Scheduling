"""业务编排服务层统一导出。

调用方：app/api/*（C/E 路由层统一通过 services/ 调用核心业务，不跨层直连数据库）。
"""

from app.services.order_service import OrderService

__all__ = ["OrderService"]
