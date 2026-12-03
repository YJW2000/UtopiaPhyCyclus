"""Bootstrap the extracted bank in its own environment and run the local workbench."""
import argparse
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import NamedTemporaryFile


ROOT = Path(__file__).resolve().parents[2]


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="启动本学科题库的浏览器工作台")
    parser.add_argument("--check", action="store_true", help="安装依赖并检查运行环境")
    parser.add_argument("--no-browser", action="store_true", help="保持服务运行，不自动打开浏览器")
    parser.add_argument("--port", type=int, help="指定本机端口（默认选择 8501–8510 中的空闲端口）")
    args = parser.parse_args()
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("--port 须在 1 到 65535 之间")
    if not ((3, 10) <= sys.version_info[:2] <= (3, 12)
            and sys.implementation.name == "cpython" and sys.maxsize > 2**32):
        raise SystemExit("请安装 64 位 CPython 3.10、3.11 或 3.12，然后重新启动。")

    os.chdir(ROOT)
    env_dir = ROOT / ".venv"
    if Path(sys.prefix).resolve() != env_dir.resolve():
        python = env_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if not python.is_file():
            print("正在创建本学科的 Python 环境……", flush=True)
            subprocess.run([sys.executable, "-m", "venv", str(env_dir)], check=True)
        command = [str(python), str(Path(__file__).resolve()), *sys.argv[1:]]
        raise SystemExit(subprocess.call(command))

    sys.path.insert(0, str(ROOT))
    from services.launcher import available_port, dependencies_ready, environment_fingerprint

    marker = ROOT / ".runtime" / "dependencies.json"
    if not dependencies_ready(ROOT, marker):
        print("正在安装题库依赖，首次启动需要联网……", flush=True)
        subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                        "-r", str(ROOT / "requirements.txt")], check=True)
        marker.parent.mkdir(exist_ok=True)
        with NamedTemporaryFile(mode="w", dir=marker.parent, encoding="utf-8", delete=False) as pending:
            json.dump({"fingerprint": environment_fingerprint(ROOT)}, pending)
        os.replace(pending.name, marker)

    entry = ROOT / "tools" / "portable_entry.py"
    if args.check:
        sys.argv = [str(entry), "--check"]
    else:
        port = args.port or available_port()
        print(f"本机题库地址 http://127.0.0.1:{port}", flush=True)
        sys.argv = [str(entry), "--port", str(port)]
        if args.no_browser:
            sys.argv.append("--no-browser")
    runpy.run_path(str(entry), run_name="__main__")


if __name__ == "__main__":
    main()
