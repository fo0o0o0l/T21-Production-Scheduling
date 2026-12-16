# T21：数字孪生驱动的产线多智能体调度系统

面向多品种、小批量制造场景的数字孪生与多智能体动态调度系统，构建完整端到端闭环：

**孪生建模 → 订单分解 → 多 Agent 协商调度 → 扰动事件注入 → 动态重调度（含前后对比） → 绩效评估**

> **开发者规范入口：** 编写代码或执行 Git 操作前，请参阅团队规范文档：[T21 项目开发总规范 V1.1](docs/T21项目开发总规范_V1.1.md)。

---

## 1. 快速上手（推荐：单端口一键启动，适合演示与交付）

系统已支持 **8000 单端口前后端统一托管**，收件人电脑**无需安装 Node.js**，也无需手动配置前端端口或环境变量。

### 唯一运行前提
- Windows 电脑已安装 **Python 3.12 或 3.13**（安装时请务必勾选 **`Add python.exe to PATH`**）。

### 启动步骤
1. 将项目文件夹（或交付压缩包解压后的目录）放到任意盘符文件夹（`C:` / `D:` / `E:` 均可，不依赖固定盘符）。
2. 双击根目录下的 **`一键启动.bat`**：
   - **首次启动**会自动创建 `.venv` 虚拟环境、安装 `backend/requirements.txt` 依赖（优先清华镜像，失败自动回退官方源），并自动初始化 `data/t21_production.db`（建齐 15 张表并写入 15 条初始基准订单）；
   - **再次启动**会自动跳过重复建库，保留之前的业务数据与实验记录；
   - 启动成功后会自动弹出浏览器访问 **`http://127.0.0.1:8000`**（同局域网设备可通过控制台打印的 `http://<本机IP>:8000` 访问，后端 Swagger 文档位于 `http://127.0.0.1:8000/docs`）。
3. 使用期间请**保持黑色启动窗口开启**；关闭窗口或在窗口内按 `Ctrl + C` 即可停止服务。

---

## 2. 系统五大核心页面与推荐演示流程

系统界面已全面中文化，推荐按以下顺序操作体验（或答辩演示）：

1. **1. 产线数字孪生监控（`/monitor`）**
   - 控制台支持 **`1x` / `2x` / `5x` 倍速自动推演**、**步进 +15 分钟**、**停止**与**重置仿真**；
   - 实时联动展示**工序完工进度条**、**仿真时钟推进进度条**、**实时甘特图（含蓝色当前时钟推进线）**、**8+ 台设备孪生矩阵**与**产线人员彩色状态标签**（`正在操作` 绿底 / `空闲待命` 蓝底 / `休班不可用` 橙底）；
   - 若尚未排产直接点击「启动仿真」或「步进 +15 分钟」，系统会自动先执行一次 `GA + 合同网` 智能排产再推进仿真。
2. **2. 订单与资源管理（`/orders`）**
   - 查看 15 条初始基准订单及产品类型（A/B/C/D）、工艺路线、换型规则、物料库存和在途补货；
   - 可现场新增生产订单，新增订单会实时同步进底层 SimPy 仿真引擎。
3. **3. 多智能体协同中心（`/agents`）**
   - 顶部展示“招标公告（CFP）→ 设备竞标（PROPOSE）→ 中标授标（ACCEPT）→ 状态回报（INFORM）”四步协同流程；
   - 按**核心协同 / 设备智能体 / 订单智能体（可折叠）**分组展示实时活跃时钟与任务状态，协商日志已翻译为通俗中文，无需阅读原始英文报文或 JSON。
4. **4. 智能调度与实时重调度（`/scheduling`）**
   - 一键对比运行 **`先到先排（FIFO）`**、**`启发式规则`** 与 **`遗传算法 + 合同网（GA_CONTRACT_NET）`** 多目标调度方案，查看 **十项硬约束自动断言** 与甘特图；
   - 支持点击 **Pareto 前沿散点图** 预览不同目标权衡点；
   - 支持现场填写参数注入 **设备故障**、**物料短缺**、**紧急插单** 三类动态扰动，实时计算重调度方案（响应 `< 5s`），并给出重调度前后核心 KPI 对比及带红线标识的甘特图。
5. **5. 实验对比分析（`/experiments`）**
   - 一键运行多场景对照实验，对比传统规则调度与多智能体智能调度的准时交付率、设备利用率、换型次数与完工时间及相对提升幅度。

### 两档“重置”按钮的区别
- **「重置仿真」**（位于监控页控制台）：仅把仿真时钟归零并清除设备故障停机窗，**保留**你手动新增的订单与跑完的对比实验记录。
- **「恢复初始数据」**（位于页面**右上角顶栏**，带二次确认弹窗）：一键清空全部历史排产方案、新增订单、扰动事件、协同日志与对比实验记录，**彻底恢复成最干净的出厂 15 订单基准状态**（刷新或重启后也不会回显旧数据）。

---

## 3. 一键打包给别人（跨盘符，不依赖固定盘符）

当你准备把当前系统发送给其他同学或放到演示电脑上时，无需手动挑文件：

1. 直接双击根目录下的 **`一键打包.bat`**（底层调用 `scripts/package_release.py`）；
2. 脚本会动态识别当前项目位置，**自动在项目文件夹的同级目录**生成干净压缩包：**`T21生产调度系统_交付包.zip`**（约 `1 MB`）：
   - **自动包含**：`一键启动.bat`、`README.md`、`.env.example`、`backend/`、`scripts/`、`data/generated/`、`frontend/dist/`；
   - **自动剔除**：`.venv/`、`node_modules/`、`.git/`、`__pycache__/`、`.pytest_cache/` 及本地数据库 `*.db`。
3. **如果你刚才修改过前端 Vue 代码**：可在项目根目录执行以下命令重新编译前端后再打包：
   ```powershell
   python scripts/package_release.py --rebuild-frontend
   ```

---

## 4. 统一技术栈与仓库目录结构

| 层次 | 统一选型 | 说明 |
| :--- | :--- | :--- |
| 操作系统 | Windows | 统一本地开发、打包与演示环境 |
| 后端语言 | Python 3.12+ / 3.13（当前推荐 `3.13.17`） | 后端业务、仿真、Agent 与算法 |
| 离散仿真 | SimPy 4.x | 数字孪生产线建模与事件推进 |
| 后端框架 | FastAPI + Pydantic 2.x + SQLAlchemy 2.x | 单端口托管、强类型接口契约与 WebSocket |
| 数据库 | SQLite 3（默认） / MySQL 8.x（可选） | 默认单文件 `data/t21_production.db` |
| 前端框架 | Vue 3 + Vite（JavaScript）+ Element Plus | 控制台界面与交互 |
| 图表与甘特图 | ECharts 5.x（`type: 'custom'` 甘特图） | 实时甘特图、Pareto 前沿、实验对比图 |
| 前端开发运行环境 | Node.js 24 LTS（推荐 `24.14.x`） | 仅前端开发或重编 `dist` 时需要；运行成品包无需 Node.js |

```text
.
├── 一键启动.bat                  # Windows 单端口一键启动脚本（不依赖固定盘符）
├── 一键打包.bat                  # Windows 一键生成同级目录交付 ZIP 脚本
├── backend/
│   ├── requirements.txt          # 后端 Python 依赖清单
│   ├── app/
│   │   ├── main.py               # FastAPI 入口（含 /api、/ws 与 frontend/dist 单端口托管）
│   │   ├── api/                  # REST 路由、WebSocket 与运行时总枢纽 _runtime_bridge.py
│   │   ├── schemas/              # Pydantic v2 跨模块公共强类型契约
│   │   ├── models/               # SQLAlchemy ORM 模型（15 张表）
│   │   ├── database/             # 数据库连接与仓储层
│   │   ├── simulation/           # SimPy 产线数字孪生模块
│   │   ├── agents/               # 四类 Agent 与合同网协议
│   │   ├── algorithms/           # FIFO、启发式、GA/NSGA-II、十项约束断言、动态重调度
│   │   ├── services/             # 业务编排层
│   │   └── experiments/          # 批量对照实验与绩效指标统计
│   └── tests/                    # pytest 单元测试与端到端集成测试（52 项）
├── frontend/
│   ├── dist/                     # Vite 生产构建产物（由后端 8000 端口直接托管）
│   └── src/                      # Vue 3 + Element Plus + ECharts 前端源码
├── scripts/
│   ├── init_database.py          # SQLite 建表与基准算例初始化脚本
│   ├── generate_data.py          # seed=42 基准算例生成器
│   ├── run_experiments.py        # 命令行批量对照实验脚本
│   └── package_release.py        # 跨盘符精简白名单打包脚本
├── data/
│   ├── generated/                # 基准算例 benchmark_case.json
│   └── results/                  # 实验原始数据与汇总 CSV
├── docs/                         # 开发规范、架构、数据库、接口与成员文档
├── .env.example                  # 环境变量模板
├── .gitignore
└── README.md
```

---

## 5. 开发者本地联调与自动化测试（手动模式）

适合开发者分端热更新联调或跑单元测试：

1. **创建后端虚拟环境并安装依赖（仓库根目录执行）：**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r backend\requirements.txt
   ```
2. **初始化数据库与基准算例（仓库根目录执行）：**
   ```powershell
   python scripts\init_database.py
   ```
3. **启动后端热更新服务（必须先进入 `backend/` 目录）：**
   ```powershell
   cd backend
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```
4. **前端开发联调或重编生产包（进入 `frontend/` 目录）：**
   ```powershell
   cd frontend
   npm ci
   npm run dev    # 本地热更新开发（5173 端口代理到 8000）
   npm run build  # 重新生成 frontend/dist（改完前端代码后需重编一次）
   ```
5. **运行全部自动化验收测试（进入 `backend/` 目录）：**
   ```powershell
   cd backend
   pytest -v
   ```
   当前测试套件涵盖仿真、多智能体合同网、算法/十项约束、批量实验、REST/WebSocket、单端口托管、一键恢复初始数据与跨盘符打包，共计 **52 项**。

---

## 6. 团队分工、Git 分支约定与常见问题排查

- **远程 Git 仓库：** `https://github.com/fo0o0o0l/T21-Production-Scheduling.git`

| 成员 | 角色 | 主责目录 | 专属开发分支 |
| :---: | :--- | :--- | :--- |
| A | 项目负责人、架构、数据层与集成 | `schemas/`, `models/`, `database/`, `services/`, `scripts/`, `docs/` | `feature/core-data` |
| B | 数字孪生与仿真负责人 | `backend/app/simulation/`, `backend/tests/test_simulation.py` | `feature/simulation` |
| C | 多 Agent 与基础接口负责人 | `backend/app/agents/`, `api/orders.py`, `api/machines.py`, `api/agents.py` | `feature/agents` |
| D | 调度算法与批量实验负责人 | `backend/app/algorithms/`, `backend/app/experiments/` | `feature/algorithms` |
| E | 前端可视化与核心联调接口负责人 | `frontend/`, `api/simulation.py`, `api/scheduling.py`, `api/events.py`, `api/experiments.py` | `feature/api-frontend` |

完整 Git 操作规范见 [开发规范第 9 章](docs/T21项目开发总规范_V1.1.md#L870-L1064)。

### 常见问题排查

| 现象 | 原因与解决方法 |
| :--- | :--- |
| 双击 `一键启动.bat` 提示找不到 Python | 目标电脑未装 Python 3.12/3.13，或安装时未勾选 `Add python.exe to PATH`，重新安装并勾选即可 |
| 手动跑 `uvicorn` 报 `No module named 'app'` | 未进入 `backend` 目录执行命令；请先 `cd backend` 再执行 `uvicorn app.main:app` |
| 提示 8000 端口被占用 | 关闭此前遗留的启动黑框或占用 8000 端口的进程后再双击 `一键启动.bat` |
| 改了前端 `.vue` 代码但单端口界面没变 | 单端口访问读取的是 `frontend/dist/`；请在 `frontend/` 执行 `npm run build` 或运行 `python scripts/package_release.py --rebuild-frontend` |
