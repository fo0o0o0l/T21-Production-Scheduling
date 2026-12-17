"""WebSocket 连接池管理器与兼容转发入口（`api/` 接口层）。

【模块职责调整说明】
- 原过渡期放在本文件的 `RuntimeBridge` 已正式下沉至业务编排层 [app/services/runtime_context.py](../../services/runtime_context.py)，
  确保分层依赖严格遵守 `api/ -> services/ -> (simulation/, agents/, algorithms/, database/)`；
- 本文件保留纯传输层 `ConnectionManager`（维护在线 WebSocket 连接池与广播）并兼容重导出 `RuntimeBridge` 与 `runtime_bridge`，
  使得已有集成测试（如 `test_api.py`）与导入路径继续 100% 兼容。

【调用方】`app/api/simulation.py`、`scheduling.py`、`events.py`、`tests/test_api.py`。
"""

from __future__ import annotations

from typing import Any
from fastapi import WebSocket
from app.services.runtime_context import RuntimeBridge, runtime_bridge


class ConnectionManager:
    """WebSocket 连接池管理器：维护全部在线前端页面的实时双工连接句柄。

    【给谁用】`simulation.py`（建连与心跳）、`scheduling.py` / `events.py`（排程及重调度广播推送）。
    【为什么单独封装？】避免个别浏览器标签页刷新或意外断线时 `send_json` 报错，影响其他在线客户端或打断正常业务接口。
    """

    def __init__(self) -> None:
        """初始化去重的在线 WebSocket 连接集合。"""
        self._connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket) -> None:
        """接受前端 WebSocket 握手请求并登记到连接池；由 `/ws/simulation` 调用。"""
        await websocket.accept()
        self._connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        """安全注销已断开的连接（使用 `discard` 不抛 KeyError）；由断开回调或异常处理调用。"""
        self._connections.discard(websocket)

    async def broadcast_json(self, payload: dict[str, Any]) -> None:
        """向全部在线客户端广播 JSON 事件帧；发送失败的死连接会在循环后统一安全清除。"""
        dead: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.discard(ws)


# 全局单例 WebSocket 连接管理器（供各 API 路由广播状态帧）
ws_manager = ConnectionManager()

__all__ = ["ConnectionManager", "RuntimeBridge", "runtime_bridge", "ws_manager"]
