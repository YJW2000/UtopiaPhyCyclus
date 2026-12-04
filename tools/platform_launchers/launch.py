"""Prepare this user's compatible Python environment and start the selected bank."""
import argparse
from contextlib import contextmanager
import errno
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import sysconfig
from tempfile import NamedTemporaryFile
import time


ROOT = Path(__file__).resolve().parents[2]


def pinned_dependencies(root):
    pins = {}
    for raw in (root / "requirements.txt").read_text(encoding="utf-8-sig").splitlines():
        line = raw.partition("#")[0].strip()
        if not line:
            continue
        match = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9_.-]*)\s*==\s*([A-Za-z0-9][A-Za-z0-9.!+_-]*)", line)
        if not match:
            raise ValueError(f"题库依赖需要准确版本号：{line}")
        name = re.sub(r"[-_.]+", "-", match[1]).lower()
        if name in pins and pins[name] != match[2]:
            raise ValueError(f"依赖版本冲突：{name}")
        pins[name] = match[2]
    return dict(sorted(pins.items()))


def environment_root(root, pins):
    local = root / ".venv"
    if local.is_dir():
        local_python = local / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        if Path(sys.prefix).resolve() == local.resolve() or not any(local.iterdir()):
            return local
        if local_python.is_file() and (local / "pyvenv.cfg").is_file():
            probe = ("import sys; sys.exit(not (sys.implementation.name == 'cpython' and "
                     "(3,10) <= sys.version_info[:2] <= (3,12) and sys.maxsize > 2**32))")
            try:
                if subprocess.run([str(local_python), "-I", "-c", probe], capture_output=True).returncode == 0:
                    return local
            except OSError:
                pass
    cache = os.getenv("UTOPIA_SHARED_ENV_DIR")
    if cache:
        shared = Path(cache).expanduser().resolve()
    elif os.name == "nt":
        shared = Path(os.getenv("LOCALAPPDATA") or Path.home() / "AppData/Local") / "UtopiaCyclus/Python"
    else:
        shared = Path.home() / ("Library/Caches" if sys.platform == "darwin" else ".cache") / "UtopiaCyclus/Python"
    identity = [sys.implementation.name, list(sys.version_info[:3]), sysconfig.get_platform(),
                os.path.normcase(str(Path(sys.base_prefix).resolve())), pins]
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:24]
    return shared / key


@contextmanager
def install_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            if handle.seek(0, os.SEEK_END) == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            while True:
                try:
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as error:
                    if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise
                    time.sleep(.2)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        # Closing the handle releases the OS lock even after an interrupted setup.
        yield


def prepare_runtime(root):
    pins = pinned_dependencies(root)
    directory = environment_root(root, pins)
    python = directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    marker = root / ".runtime/platform-python.json"
    marker.parent.mkdir(parents=True, exist_ok=True)
    lock = marker.parent / "platform-install.lock" if directory.parent == root else directory.with_suffix(".lock")
    with install_lock(lock):
        if not python.is_file() or not (directory / "pyvenv.cfg").is_file():
            print("正在创建题库的 Python 环境……", flush=True)
            subprocess.run([sys.executable, "-m", "venv", str(directory)], check=True)
        check = ("import sys,json,importlib.metadata as m; from pathlib import Path; "
                 "sys.exit(not (Path(sys.prefix).resolve() == Path(sys.argv[1]).resolve() and "
                 "all(m.version(k) == v for k,v in json.loads(sys.argv[2]).items())))")
        probe = [str(python), "-I", "-c", check, str(directory), json.dumps(pins)]
        if subprocess.run(probe, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
            if subprocess.run([str(python), "-m", "pip", "--version"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode:
                subprocess.run([str(python), "-m", "ensurepip", "--upgrade"], check=True)
            print("正在安装题库依赖，首次启动需要联网……", flush=True)
            subprocess.run([str(python), "-m", "pip", "install", "--disable-pip-version-check",
                            "--no-compile", "-r", str(root / "requirements.txt")], check=True)
            subprocess.run(probe, check=True)
        with NamedTemporaryFile(mode="w", dir=marker.parent, encoding="utf-8", delete=False) as pending:
            json.dump({"python": str(python)}, pending)
        os.replace(pending.name, marker)
    return python


def main():
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    os.environ["PYTHONIOENCODING"] = "utf-8:replace"
    parser = argparse.ArgumentParser(description="启动本学科题库的浏览器工作台")
    parser.add_argument("--check", action="store_true", help="安装依赖并检查运行环境")
    parser.add_argument("--no-browser", action="store_true", help="保持服务运行，不自动打开浏览器")
    parser.add_argument("--port", type=int, help="指定本机端口（默认选择 8501–8510 中的空闲端口）")
    parser.add_argument("--source", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--repair", action="store_true", help="重新检查源码环境并修复依赖")
    parser.add_argument("--setup-components", action="store_true", help="准备配置并验证中文 PDF 与本机 Codex 登录")
    args = parser.parse_args()
    if args.repair and not args.source:
        parser.error("--repair 用于源码启动器")
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("--port 须在 1 到 65535 之间")
    if not ((3, 10) <= sys.version_info[:2] <= (3, 12)
            and sys.implementation.name == "cpython" and sys.maxsize > 2**32):
        raise SystemExit("请安装 64 位 CPython 3.10、3.11 或 3.12，然后重新启动。")

    os.chdir(ROOT)
    python = prepare_runtime(ROOT)
    sys.path.insert(0, str(ROOT))
    from services.launcher import available_port
    entry = ROOT / "tools" / "portable_entry.py"
    if args.setup_components:
        raise SystemExit(subprocess.call([str(python), str(entry), "--setup-components"]))
    if args.source and not args.check:
        options = ["--port", str(args.port)] if args.port else []
        if args.no_browser:
            options.append("--no-browser")
        if args.repair:
            options.append("--repair")
        raise SystemExit(subprocess.call([str(python), "-m", "services.launcher", *options], cwd=ROOT))
    if args.check:
        sys.argv = [str(entry), "--check"]
    else:
        port = args.port or available_port()
        print(f"本机题库地址 http://127.0.0.1:{port}", flush=True)
        sys.argv = [str(entry), "--port", str(port)]
        if args.no_browser:
            sys.argv.append("--no-browser")
    if Path(sys.prefix).resolve() == python.parent.parent.resolve():
        runpy.run_path(str(entry), run_name="__main__")
    else:
        raise SystemExit(subprocess.call([str(python), *sys.argv]))


if __name__ == "__main__":
    main()
