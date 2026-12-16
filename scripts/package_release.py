"""T21 交付压缩包一键构建脚本（跨盘符、零硬编码路径，输出到项目同级目录）。

【核心设计原则】
1. 路径全动态推导：基于脚本自身物理路径自动定位项目根目录，默认将成品压缩包输出到
   “项目目录的同级目录”（即 `PROJECT_ROOT.parent`），无论项目放在 C 盘、D 盘、E 盘或任意子文件夹均可正常运行；
2. 精简白名单打包：仅打包交付运行所需的源码、脚本、出厂基准算例与前端编译产物（`frontend/dist`），
   自动剔除 `.venv`、`node_modules`、`.git`、`__pycache__` 及本地 `.db` 文件，控制体积并避免覆盖他人环境；
3. 原子替换防损坏：先写入临时 `.zip.tmp` 文件，全部写入成功后再原子替换目标 `.zip`，中断也不会留下坏压缩包。

【调用方式】
- 双击仓库根目录的 `一键打包.bat`（推荐）；
- 或命令行执行：`python scripts/package_release.py`（支持 `--output <路径>` 与 `--rebuild-frontend`）。
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

# 动态定位项目根目录与默认同级输出路径（禁止写死任何盘符）
PROJECT_ROOT: Path = Path(__file__).resolve().parents[1]
DEFAULT_ARCHIVE_NAME: str = "T21生产调度系统_交付包.zip"
DEFAULT_ARCHIVE_ROOT: str = "T21生产调度系统"
DEFAULT_OUTPUT_PATH: Path = PROJECT_ROOT.parent / DEFAULT_ARCHIVE_NAME

# 根目录必需/建议随包发布的单文件白名单
INCLUDE_ROOT_FILES: tuple[str, ...] = (
    "一键启动.bat",
    "README.md",
    ".env.example",
)

# 递归打包的目录白名单（相对 PROJECT_ROOT）
INCLUDE_DIRS: tuple[str, ...] = (
    "backend",
    "scripts",
    "data/generated",
    "frontend/dist",
)

# 扫描时强制跳过的目录名（开发缓存、虚拟环境、版本库与运行时临时目录）
EXCLUDED_DIR_NAMES: frozenset[str] = frozenset(
    {
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".venv",
        "venv",
        "node_modules",
        ".git",
        ".idea",
        ".vscode",
        "logs",
        "tmp",
    }
)

# 扫描时强制剔除的文件后缀（编译字节码、本地数据库、日志与嵌套压缩包）
EXCLUDED_SUFFIXES: frozenset[str] = frozenset(
    {
        ".pyc",
        ".pyo",
        ".pyd",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".db-wal",
        ".db-journal",
        ".log",
        ".zip",
    }
)


def ensure_frontend_dist(project_root: Path, rebuild: bool = False) -> None:
    """确认前端静态构建产物 `frontend/dist/index.html` 已就绪；缺失或显式指定时调用 `npm run build`。

    【为什么打包前要检查 `frontend/dist`？】
    接收压缩包的电脑无需安装 Node.js，前端页面全靠 `backend/app/main.py` 托管 `frontend/dist`，
    若漏掉构建产物会导致打开网页看不到界面。
    """
    dist_index = project_root / "frontend" / "dist" / "index.html"
    if not rebuild and dist_index.is_file():
        return

    npm_exe = shutil.which("npm")
    if npm_exe is None:
        raise RuntimeError(
            "未检测到 frontend/dist/index.html，且本机未安装 Node.js/npm，无法自动编译前端页面。\n"
            "请先在已装 Node.js 的机器进入 frontend 目录执行 npm install && npm run build 后再打包。"
        )

    frontend_dir = project_root / "frontend"
    print(f"[打包] 正在编译前端静态资源（目录：{frontend_dir}）...")
    subprocess.run([npm_exe, "run", "build"], cwd=str(frontend_dir), check=True)
    if not dist_index.is_file():
        raise RuntimeError(f"前端编译完成但仍未找到产物文件：{dist_index}")


def collect_release_files(
    project_root: Path,
    archive_root: str = DEFAULT_ARCHIVE_ROOT,
) -> list[tuple[Path, str]]:
    """按白名单与排除规则收集待压缩文件清单，并映射为压缩包内统一 `/` 分隔的相对路径。

    【调用方】本模块 `create_release_archive()`。
    """
    collected: list[tuple[Path, str]] = []

    for filename in INCLUDE_ROOT_FILES:
        file_path = project_root / filename
        if file_path.is_file():
            collected.append((file_path, f"{archive_root}/{filename}"))

    for rel_dir in INCLUDE_DIRS:
        base_dir = project_root / rel_dir
        if not base_dir.is_dir():
            continue
        for current_root, dir_names, file_names in os.walk(base_dir):
            # 原地裁剪排除目录，避免无效深入扫描 .pytest_cache / __pycache__
            dir_names[:] = sorted(d for d in dir_names if d not in EXCLUDED_DIR_NAMES)
            current_path = Path(current_root)
            for fname in sorted(file_names):
                src = current_path / fname
                if src.suffix.lower() in EXCLUDED_SUFFIXES:
                    continue
                rel_posix = src.relative_to(project_root).as_posix()
                collected.append((src, f"{archive_root}/{rel_posix}"))

    collected.sort(key=lambda item: item[1])
    return collected


def create_release_archive(
    project_root: Path = PROJECT_ROOT,
    output_path: Path | None = None,
    rebuild_frontend: bool = False,
) -> tuple[Path, int]:
    """生成干净的可移植交付 ZIP 压缩包，默认输出至项目目录的同级父目录。

    【返回值】`(最终生成压缩包绝对路径, 包内文件总数)`。
    【调用方】本脚本 `main()`、`tests/test_api.py`。
    """
    resolved_root = project_root.resolve()
    target_zip = (
        output_path.resolve()
        if output_path is not None
        else (resolved_root.parent / DEFAULT_ARCHIVE_NAME).resolve()
    )
    target_zip.parent.mkdir(parents=True, exist_ok=True)

    ensure_frontend_dist(resolved_root, rebuild=rebuild_frontend)
    files = collect_release_files(resolved_root)
    if not files:
        raise RuntimeError(f"未在目录 {resolved_root} 收集到任何可打包文件，请检查目录结构。")

    # 先写入临时文件并在完成后原子替换，防止中途异常破坏已有压缩包
    tmp_zip = target_zip.with_name(f"{target_zip.name}.tmp")
    try:
        with zipfile.ZipFile(
            tmp_zip,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
        ) as zf:
            for src_path, arc_name in files:
                zf.write(src_path, arcname=arc_name)
        os.replace(tmp_zip, target_zip)
    finally:
        if tmp_zip.exists():
            tmp_zip.unlink(missing_ok=True)

    return target_zip, len(files)


def main() -> None:
    """命令行主入口：解析参数并输出交付压缩包路径、文件数与体积摘要。"""
    parser = argparse.ArgumentParser(description="一键生成 T21 产线多智能体调度系统可移植交付压缩包")
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="可选自定义输出 ZIP 路径；默认自动放到项目同级目录",
    )
    parser.add_argument(
        "--rebuild-frontend",
        action="store_true",
        help="打包前强制重新执行 npm run build 编译前端静态资源",
    )
    args = parser.parse_args()

    archive_path, file_count = create_release_archive(
        project_root=PROJECT_ROOT,
        output_path=args.output,
        rebuild_frontend=args.rebuild_frontend,
    )
    size_mb = archive_path.stat().st_size / (1024 * 1024)

    print("=" * 60)
    print("  T21 交付压缩包已生成完成！")
    print("=" * 60)
    print(f"  项目源目录: {PROJECT_ROOT}")
    print(f"  压缩包位置: {archive_path}")
    print(f"  包含文件数: {file_count} 个")
    print(f"  压缩包大小: {size_mb:.2f} MB")
    print("-" * 60)
    print("  发送给别人后使用步骤：")
    print("  1. 对方电脑安装 Python 3.12 或 3.13（勾选 Add python.exe to PATH）")
    print("  2. 解压压缩包到任意盘符文件夹")
    print("  3. 进入解压目录双击「一键启动.bat」即可使用（无需 Node.js）")
    print("=" * 60)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[错误] 打包失败: {exc}", file=sys.stderr)
        sys.exit(1)
