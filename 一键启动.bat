@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
title T21 数字孪生驱动的产线多智能体调度系统

set "PROJECT_ROOT=%~dp0"
if "%PROJECT_ROOT:~-1%"=="\" set "PROJECT_ROOT=%PROJECT_ROOT:~0,-1%"
set "VENV_PYTHON=%PROJECT_ROOT%\.venv\Scripts\python.exe"
set "REQ_FILE=%PROJECT_ROOT%\backend\requirements.txt"
set "DB_FILE=%PROJECT_ROOT%\data\t21_production.db"
set "DIST_INDEX=%PROJECT_ROOT%\frontend\dist\index.html"

echo ============================================================
echo   T21 数字孪生驱动的产线多智能体调度系统 - 一键启动
echo ============================================================
echo.

:: 1. 检查或自动创建 Python 虚拟环境
if not exist "%VENV_PYTHON%" (
    echo [1/4] 未检测到虚拟环境 .venv，正在查找本机 Python...
    set "SYS_PYTHON="
    for /f "delims=" %%i in ('python -c "import sys; print(sys.executable)" 2^>nul') do (
        if not defined SYS_PYTHON set "SYS_PYTHON=%%i"
    )
    if not defined SYS_PYTHON (
        for /f "delims=" %%i in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do (
            if not defined SYS_PYTHON set "SYS_PYTHON=%%i"
        )
    )
    if not defined SYS_PYTHON (
        echo [错误] 未在本机找到可用的 Python。
        echo 请先安装 Python 3.12 或 3.13，安装时务必勾选 "Add python.exe to PATH"。
        echo.
        pause
        exit /b 1
    )
    echo [1/4] 正在使用 "!SYS_PYTHON!" 创建虚拟环境 .venv...
    "!SYS_PYTHON!" -m venv "%PROJECT_ROOT%\.venv"
    if !errorlevel! neq 0 (
        echo [错误] 创建虚拟环境失败，请检查 Python 安装是否完整。
        pause
        exit /b 1
    )
) else (
    echo [1/4] 虚拟环境已就绪: "%VENV_PYTHON%"
)

:: 2. 检查后端核心依赖，缺失时自动安装
"%VENV_PYTHON%" -c "import uvicorn, fastapi, sqlalchemy, simpy, numpy, pandas, deap" >nul 2>&1
if !errorlevel! neq 0 (
    echo [2/4] 检测到缺少后端依赖，正在安装 requirements.txt（优先使用清华镜像）...
    "%VENV_PYTHON%" -m pip install -r "%REQ_FILE%" -i https://pypi.tuna.tsinghua.edu.cn/simple
    if !errorlevel! neq 0 (
        echo [2/4] 清华镜像安装失败，正在尝试官方 PyPI 源...
        "%VENV_PYTHON%" -m pip install -r "%REQ_FILE%"
        if !errorlevel! neq 0 (
            echo [错误] 后端依赖安装失败，请检查网络连接或 Python 版本后重试。
            pause
            exit /b 1
        )
    )
) else (
    echo [2/4] 后端核心依赖检查通过
)

:: 3. 首次启动自动初始化数据库（若已存在则保留现有数据）
if not exist "%DB_FILE%" (
    echo [3/4] 首次启动，正在初始化 SQLite 数据库与基准算例...
    "%VENV_PYTHON%" "%PROJECT_ROOT%\scripts\init_database.py"
    if !errorlevel! neq 0 (
        echo [错误] 数据库初始化失败，请查看上方报错信息。
        pause
        exit /b 1
    )
) else (
    echo [3/4] 数据库文件已存在，保留当前业务数据
)

:: 4. 检查前端打包产物是否存在
if not exist "%DIST_INDEX%" (
    echo [警告] 未找到 frontend\dist\index.html，当前仅可访问后端 API 文档。
    echo        如需单端口打开网页，请先在 frontend 目录执行 npm install 与 npm run build。
) else (
    echo [4/4] 前端静态页面已就绪，将由 8000 端口统一托管
)

set "LAN_IP="
for /f "delims=" %%i in ('"%VENV_PYTHON%" -c "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('8.8.8.8',80)); print(s.getsockname()[0]); s.close()" 2^>nul') do (
    if not defined LAN_IP set "LAN_IP=%%i"
)

echo.
echo ============================================================
echo   服务正在启动，请保持此窗口开启（关闭窗口即停止系统）
echo   本机访问地址:   http://127.0.0.1:8000
if defined LAN_IP (
    echo   局域网访问地址: http://!LAN_IP!:8000
) else (
    echo   局域网访问地址: http://^<本机IPv4^>:8000
)
echo   后端接口文档:   http://127.0.0.1:8000/docs
echo ============================================================
echo.

:: 延迟 2 秒后自动打开系统首页
start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8000"

:: 必须进入 backend 目录再启动 uvicorn，避免找不到 app 模块
cd /d "%PROJECT_ROOT%\backend"
"%VENV_PYTHON%" -m uvicorn app.main:app --host 0.0.0.0 --port 8000

if !errorlevel! neq 0 (
    echo.
    echo [提示] 服务异常退出（可能是 8000 端口已被其他程序占用）。
    pause
)
endlocal
