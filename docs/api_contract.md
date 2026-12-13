# T21 前后端 HTTP 与 WebSocket 接口契约

> 状态：待完善（Day 2 由成员 A 与成员 E 对齐请求/响应 Schema 示例后补充）。

## 用途说明

- 统一约定 `/api/v1/*` 全部 REST 接口路径、请求体、统一响应包装 `{code, message, data}` 与错误码。
- 约定 `/ws/simulation` WebSocket 实时推送事件类型与消息格式（参考 [T21 项目开发总规范 V1.1](T21项目开发总规范_V1.1.md) 第 7.4 节）。
