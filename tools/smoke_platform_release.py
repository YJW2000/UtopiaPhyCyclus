"""Start an extracted host package and exercise its live Streamlit session."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.request import build_opener, ProxyHandler
import zipfile


def smoke(archive, shared_env=None):
    with TemporaryDirectory() as folder:
        cache = (shared_env or Path(folder) / 'python-cache').resolve()
        env = dict(os.environ, UTOPIA_SHARED_ENV_DIR=str(cache))
        if os.name == 'nt':
            with zipfile.ZipFile(archive) as package:
                package.extractall(folder)
        else:
            # Match Finder extraction, including executable permissions.
            subprocess.run(['unzip', '-q', str(archive.resolve()), '-d', folder], check=True)
        app = Path(folder) / archive.stem
        if os.name == 'nt':
            launcher = [os.environ['COMSPEC'], '/d', '/c', 'Start-Windows.cmd']
        else:
            launcher = ['./Start-Mac.command']
        subprocess.run([*launcher, '--check'], cwd=app, stdin=subprocess.DEVNULL, env=env, check=True, timeout=900)
        marker = json.loads((app / '.runtime/platform-python.json').read_text(encoding='utf-8'))
        python = Path(marker['python'])
        if cache not in python.parents or not python.is_file() or (app / '.venv').exists():
            raise AssertionError(f'Fresh package did not use its shared environment: {python}')
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        opener = build_opener(ProxyHandler({}))
        process = subprocess.Popen([str(python), 'tools/portable_entry.py', '--no-browser',
                                    '--port', str(port)], cwd=app, env=env)
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f'Server exited with {process.returncode}')
                try:
                    with opener.open(url + '/_stcore/health', timeout=1) as response:
                        if response.read() == b'ok':
                            break
                except OSError:
                    time.sleep(.25)
            else:
                raise TimeoutError('The extracted application did not become ready')
            test_tools = str(Path(__file__).resolve().parent)
            subprocess.run([str(python), '-c', 'import asyncio,sys; sys.path.insert(0, sys.argv[2]); '
                            'from verify_release import frozen_session; print(asyncio.run(frozen_session(int(sys.argv[1]))))',
                            str(port), test_tools], cwd=app, check=True)
            assert not list((app / 'chapters').rglob('*.tex'))
        finally:
            process.terminate()
            process.wait(timeout=30)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--shared-env', type=Path, help='Reuse this isolated test cache across multiple subjects')
    args = parser.parse_args()
    smoke(args.archive, args.shared_env)
