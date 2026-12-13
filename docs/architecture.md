# T21 系统总体架构与 Agent 协同设计

> 状态：待完善（随 Day 1–2 架构定稿与各模块设计说明汇总补充）。

## 用途说明

- 记录后端分层依赖关系（`api → services → simulation / agents / algorithms / database`）。
- 详细说明 `OrderAgent ↔ SchedulerAgent ↔ DeviceAgent / MaterialAgent` 合同网协同与 GA/NSGA-II 全局寻优的混合架构，以及 SimPy 数字孪生闭环与重调度规则（参考 [T21 项目开发总规范 V1.1](T21项目开发总规范_V1.1.md) 第 7.0 节）。
