"""业务编排服务层（Service Layer）统一导出入口。

【架构职责区分（答辩必懂）】
- `repositories/` 只管把单张表或几张关联表的数据读出来/写进去（数据访问）；
- `services/` 负责把业务校验规则（如“下单前必须检查产品工艺是否存在”、“已完成订单不可删/不可回退”）串联起来；
- `api/` 路由层不直接写 SQL 或跨越仓储层，统一调用 `services/` 完成业务逻辑，实现清晰分层与解耦。

【调用方】`app/api/` 路由层、`tests/test_order_service.py`。
"""

from app.services.order_service import OrderService

__all__ = ["OrderService"]
