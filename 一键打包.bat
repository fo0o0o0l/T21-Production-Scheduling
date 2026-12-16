@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul
title T21 交付包一键压缩工具

set "PROJECT_ROOT=%~dp0"
if "%PROJECT_ROOT:~-1%"=="\" set "PROJECT_ROOT=%PROJECT_ROOT:~0,-1%"
set "PACK_SCRIPT=%PROJECT_ROOT%\scripts\package_release.py"

echo ============================================================
echo   T21 数字孪生调度系统 - 一键生成压缩交付包
echo   （输出路径自动设为项目同级目录，不依赖特定盘符）
echo ============================================================
echo.

:: 解析是否跳过末尾暂停提示，其余参数透传给 package_release.py
set "NEED_PAUSE=1"
set "FORWARD_ARGS="
:parse_args
if "%~1"=="" goto args_done
if /i "%~1"=="--no-pause" (
    set "NEED_PAUSE=0"
    shift
    goto parse_args
)
set "FORWARD_ARGS=!FORWARD_ARGS! "%~1""
shift
goto parse_args
:args_done

:: 动态定位可用 Python（优先使用项目 .venv，若无则回退本机 python / py -3）
set "PY_EXE="
if exist "%PROJECT_ROOT%\.venv\Scripts\python.exe" (
    set "PY_EXE=%PROJECT_ROOT%\.venv\Scripts\python.exe"
)
if not defined PY_EXE (
    for /f "delims=" %%i in ('python -c "import sys; print(sys.executable)" 2^>nul') do (
        if not defined PY_EXE set "PY_EXE=%%i"
    )
)
if not defined PY_EXE (
    for /f "delims=" %%i in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do (
        if not defined PY_EXE set "PY_EXE=%%i"
    )
)
if not defined PY_EXE (
    echo [错误] 未检测到可用的 Python 解释器，请先安装 Python 3.12/3.13。
    if "!NEED_PAUSE!"=="1" pause
    exit /b 1
)

if not exist "%PACK_SCRIPT%" (
    echo [错误] 未找到打包脚本: "%PACK_SCRIPT%"
    if "!NEED_PAUSE!"=="1" pause
    exit /b 1
)

"!PY_EXE!" "%PACK_SCRIPT%" !FORWARD_ARGS!
set "PACK_EXIT=!errorlevel!"

if !PACK_EXIT! neq 0 (
    echo.
    echo [失败] 压缩包生成失败，请检查上方报错信息。
    if "!NEED_PAUSE!"=="1" pause
    exit /b !PACK_EXIT!
)

echo.
if "!NEED_PAUSE!"=="1" pause
exit /b 0
