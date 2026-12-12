"""准备本地运行环境，构建前端并启动 Job Atlas。"""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
VENV = ROOT / ".venv"
WINDOWS = os.name == "nt"
PYTHON = VENV / ("Scripts/python.exe" if WINDOWS else "bin/python")
MIRROR = "https://repo.huaweicloud.com/repository"


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def outdated(target, sources):
    return not target.exists() or any(p.stat().st_mtime_ns > target.stat().st_mtime_ns for p in sources)


def prepare_python():
    if not PYTHON.is_file():
        run(sys.executable, "-m", "venv", VENV)
    compute = ROOT / "pipeline/requirements-compute.txt"
    query = ROOT / "pipeline/requirements-query.txt"
    marker = VENV / ".job-atlas-ready"
    if outdated(marker, [compute, query]):
        print("正在安装 Python 依赖…", flush=True)
        run(PYTHON, "-m", "pip", "install", "--disable-pip-version-check",
            "-i", MIRROR + "/pypi/simple", "-r", compute, "-r", query)
        marker.touch()


def prepare_web():
    # 已构建的网站可以直接启动，只有前端或依赖发生变化时才需要 Node.js。
    packages = [WEB / "package.json", WEB / "package-lock.json"]
    inputs = packages + [WEB / "index.html", WEB / "vite.config.js"]
    for folder in ("src", "public"):
        inputs.extend(p for p in (WEB / folder).rglob("*") if p.is_file())
    if not outdated(WEB / "dist/index.html", inputs):
        return
    if WINDOWS:
        from web.setup_node import install
        node = install()
        os.environ["PATH"] = str(node) + os.pathsep + os.environ["PATH"]
        os.environ["npm_config_cache"] = str(ROOT / ".tools/npm-cache")
        npm = node / "npm.cmd"
    else:
        npm = "npm"
    marker = WEB / "node_modules/.job-atlas-ready"
    if outdated(marker, packages):
        print("正在安装前端依赖…", flush=True)
        run(npm, "--prefix", "web", "ci", "--no-audit", "--no-fund", "--registry=" + MIRROR + "/npm/")
        marker.touch()
    run(npm, "--prefix", "web", "run", "build")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=28055, help="本机服务端口")
    parser.add_argument("--prepare-only", action="store_true", help="只安装依赖并构建页面")
    args = parser.parse_args()
    os.environ["PYTHONUTF8"] = "1"
    prepare_python()
    prepare_web()
    if not args.prepare_only:
        print(f"打开 http://127.0.0.1:{args.port}/#market 查看岗位地图，按 Ctrl+C 停止服务。", flush=True)
        run(PYTHON, "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", str(args.port))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
