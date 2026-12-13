# T21：数字孪生驱动的产线多智能体调度系统

面向多品种、小批量制造场景的数字孪生与多智能体动态调度系统，构建完整端到端闭环：

**孪生建模 → 订单分解 → 多 Agent 协商调度 → 扰动事件注入 → 动态重调度（含前后对比） → 绩效评估**

> **全员与 AI 助手必读：** 编写任何代码或执行 Git 操作前，请先阅读统一开发规范：[T21 项目开发总规范 V1.1](docs/T21项目开发总规范_V1.1.md)。

---

## 1. 统一技术栈与环境要求

| 层次 | 统一选型 | 说明 |
| :--- | :--- | :--- |
| 操作系统 | Windows | 统一本地开发与验收环境 |
| 后端语言 | Python 3.13.x（推荐 `3.13.17`） | 后端业务、仿真、Agent 与算法 |
| 离散仿真 | SimPy 4.x | 数字孪生产线建模与事件推进 |
| 后端框架 | FastAPI + Pydantic 2.x + SQLAlchemy 2.x | 强类型接口契约、HTTP API 与 WebSocket |
| 数据库 | SQLite 3（默认） / MySQL 8.x（可选） | 默认单文件 `data/t21_production.db` |
| 前端框架 | Vue 3 + Vite（JavaScript）+ Element Plus | Web 控制台 |
| 图表与甘特图 | ECharts 5.x（`type: 'custom'` 甘特图） | 甘特图、Pareto 前沿散点图、实验对比图 |
| 前端运行环境 | Node.js 24 LTS（推荐 `24.14.x`） | 统一使用 `npm ci` 安装锁定依赖 |

---

## 2. 团队分工与 Git 分支约定

- **远程 Git 仓库：** `https://github.com/fo0o0o0l/T21-Production-Scheduling.git`

| 成员 | 姓名（待补充） | 角色 | 主责目录 | 专属开发分支 |
| :---: | :--- | :--- | :--- | :--- |
| A | 成员 A | 项目负责人、架构、数据层与集成 | `schemas/`, `models/`, `database/`, `services/`, `scripts/`, `docs/` | `feature/core-data` |
| B | 成员 B | 数字孪生与仿真负责人 | `backend/app/simulation/`, `backend/tests/test_simulation.py` | `feature/simulation` |
| C | 成员 C | 多 Agent 与基础接口负责人 | `backend/app/agents/`, `api/orders.py`, `api/machines.py`, `api/agents.py` | `feature/agents` |
| D | 成员 D | 调度算法与批量实验负责人 | `backend/app/algorithms/`, `backend/app/experiments/` | `feature/algorithms` |
| E | 成员 E | 前端可视化与核心联调接口负责人 | `frontend/`, `api/simulation.py`, `api/scheduling.py`, `api/events.py`, `api/experiments.py` | `feature/api-frontend` |

---

## 3. 仓库目录结构

```text
.
├── backend/
│   ├── app/
│   │   ├── api/            # FastAPI 路由与 WebSocket
│   │   ├── schemas/        # Pydantic v2 跨模块公共强类型契约
│   │   ├── models/         # SQLAlchemy ORM 模型
│   │   ├── database/       # 数据库连接与仓储层
│   │   ├── simulation/     # SimPy 产线数字孪生模块
│   │   ├── agents/         # 四类 Agent 与合同网协议
│   │   ├── algorithms/     # FIFO、启发式、GA/NSGA-II、约束断言、重调度
│   │   ├── services/       # 业务编排层
│   │   └── experiments/    # 批量实验运行与绩效指标统计
│   └── tests/              # pytest 单元测试与集成测试
├── frontend/
│   └── src/                # Vue 3 + Element Plus + ECharts 前端页面
├── scripts/                # 数据库初始化、基准数据生成与实验脚本
├── data/
│   ├── generated/          # 固定随机种子基准算例
│   └── results/            # 实验原始数据与汇总 CSV
├── docs/                   # 开发规范、架构、数据库、接口与成员文档
├── .env.example            # 环境变量模板
├── .gitignore
└── README.md
```

---

## 4. 组员首次拉取仓库与建分支（速查）

完整 Git 与 AI 代操 SOP 见 [开发规范第 9 章](docs/T21项目开发总规范_V1.1.md#L870-L1064)。首次入组只需执行一次（以成员 B 为例，请替换姓名与分支名）：

```powershell
git clone https://github.com/fo0o0o0l/T21-Production-Scheduling.git
cd T21-Production-Scheduling
git config user.name "Member_B"
git config user.email "member_b@example.com"
git checkout -b feature/simulation origin/dev
git push -u origin feature/simulation
```

---

## 5. 本地初始化与启动（代码就绪后按此运行）

1. **环境变量准备：** 复制 `.env.example` 为 `.env`。
2. **后端环境（进入 `backend/`）：**
   ```powershell
   py -3.13 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
3. **初始化 SQLite 数据库与基准数据（根目录执行）：**
   ```powershell
   python scripts/init_database.py
   python scripts/generate_data.py
   ```
4. **启动后端（`backend/` 目录）：**
   ```powershell
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```
5. **启动前端（`frontend/` 目录）：**
   ```powershell
   npm ci
   npm run dev
   ```
