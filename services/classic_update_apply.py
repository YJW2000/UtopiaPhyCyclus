"""Apply a verified classic release from a detached standard-library-only process."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler


def sha256(path):
    result = hashlib.sha256()
    with path.open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def atomic_json(path, data):
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='utf-8') as stream:
        json.dump(data, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def safe_name(name):
    if not isinstance(name, str):
        raise ValueError('文件清单路径无效。')
    parts = PurePosixPath(name).parts
    if (not parts or name != '/'.join(parts) or name.startswith('/') or '\\' in name or ':' in name
            or any(p in ('.', '..') or p.endswith((' ', '.')) or PureWindowsPath(p).is_reserved()
                   or any(ord(c) < 32 for c in p) for p in parts)):
        raise ValueError(f'发行文件路径无效：{name}')
    return name


def software_file(name):
    """Bank contents and local config never take part, even if listed by a release."""
    parts = safe_name(name).casefold().split('/')
    if parts[0] in {'chapters', 'output', 'deliverables', '导出文件'}:
        return False
    if parts[0] == 'test paper group' and (len(parts) < 3 or parts[1] != '主题模板'):
        return False
    if any(p == '.env' or p.startswith('.env.') or p in {
            '.git', '.backups', '.venv', '.runtime', '.tikz_cache', '__pycache__',
            '相关图', 'secrets.toml', '.utopia-version'} for p in parts):
        return False
    return not (parts[-1].endswith(('.csv', '.db')) or '.sqlite' in parts[-1])


def target_file(root, name):
    path = root.joinpath(*safe_name(name).split('/'))
    if path.resolve() != path or any(p.is_symlink() for p in (path, *path.parents) if root in p.parents):
        raise ValueError(f'软件路径含符号链接：{name}')
    if path.exists() and not path.is_file():
        raise ValueError(f'文件与现有目录重名：{name}')
    return path


def update_store(root):
    directory = root / '.runtime' / 'version-update'
    if directory != directory.resolve():
        raise ValueError('更新工作目录含符号链接。')
    directory.mkdir(parents=True, exist_ok=True)
    return directory


@contextmanager
def exclusive(directory):
    with (directory / 'lock').open('a+b') as handle:
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise RuntimeError('另一个更新操作正在进行。') from error
        yield


def manifest_files(directory):
    path = directory / 'release-manifest.json'
    files = read_json(path)['files']
    if not isinstance(files, dict) or 'release-manifest.json' in files:
        raise ValueError('文件清单格式无效。')
    checked = {}
    folded = set()
    for name, digest in files.items():
        safe_name(name)
        if name.casefold() in folded or not re.fullmatch('[0-9a-f]{64}', str(digest)):
            raise ValueError('文件清单有重复路径或无效校验值。')
        folded.add(name.casefold())
        if software_file(name):
            checked[name] = digest
    checked['release-manifest.json'] = sha256(path)
    return checked


def zip_changes(root, stage):
    old = manifest_files(root)
    new = manifest_files(stage)
    changed = []
    for name in sorted(old.keys() | new.keys(), key=lambda n: (n == 'release-manifest.json', n)):
        if old.get(name) == new.get(name):
            continue
        path = target_file(root, name)
        current = sha256(path) if path.is_file() else None
        if current == new.get(name):
            continue
        if current != old.get(name):
            raise ValueError(f'此文件有本地改动或名称冲突，已保留：{name}')
        changed.append(name)
    return changed


def replace_file(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=target.parent)
    os.close(fd)
    try:
        shutil.copy2(source, name)
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)


def restore_zip(root, job, names):
    for name in reversed(names):
        path = target_file(root, name)
        backup = job / 'previous' / name
        if backup.is_file():
            replace_file(backup, path)
        else:
            path.unlink(missing_ok=True)


def apply_zip(root, job):
    stage = job / 'stage'
    changes = zip_changes(root, stage)
    files = manifest_files(stage)
    for name in changes:
        if name in files and sha256(stage / name) != files[name]:
            raise ValueError(f'暂存文件校验失败：{name}')
        original = target_file(root, name)
        if original.is_file():
            backup = job / 'previous' / name
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(original, backup)
    atomic_json(job / 'journal.json', changes)
    for name in changes:
        path = target_file(root, name)
        if name in files:
            replace_file(stage / name, path)
        else:
            path.unlink()


def git(root, *args):
    result = subprocess.run(['git', '-c', 'core.hooksPath=' + os.devnull, *args],
                            cwd=root, capture_output=True, timeout=90,
                            env={**os.environ, 'GIT_TERMINAL_PROMPT': '0'})
    if result.returncode:
        raise RuntimeError(result.stderr.decode('utf-8', 'replace').strip() or 'Git 检查失败。')
    return result.stdout.decode('utf-8', 'surrogateescape').strip()


BRANCHES = {'physics': 'main', 'math': 'codex/math-bank', 'chemistry': 'codex/chemistry-bank'}


def preflight_git(root, subject, commit, version):
    if git(root, 'branch', '--show-current') != BRANCHES[subject]:
        raise ValueError(f'源码更新需要位于 {BRANCHES[subject]} 分支。')
    if git(root, 'status', '--porcelain=v1', '--untracked-files=no'):
        raise ValueError('源码有未提交的改动，请先保存到 Git 后再更新。')
    if git(root, 'show', f'{commit}:VERSION') != version:
        raise ValueError('Git 发行提交中的 VERSION 与版本号不符。')
    git(root, 'merge-base', '--is-ancestor', 'HEAD', commit)
    for name in git(root, 'diff', '--name-only', '-z', '--no-renames', 'HEAD', commit).split('\0'):
        if name and not software_file(name) and name != 'chapters/README.md':
            raise ValueError(f'发行提交涉及本机数据路径：{name}')


def rollback(root, job, plan):
    journal = job / 'journal.json'
    if not journal.exists():
        return
    if plan['kind'] == 'git':
        if git(root, 'rev-parse', 'HEAD') == plan['commit']:
            git(root, 'reset', '--keep', plan['previous'])
    else:
        restore_zip(root, job, read_json(journal))
    journal.unlink()


def pending_job(store):
    name = read_json(store / 'pending.json')
    if not isinstance(name, str) or not re.fullmatch('job-[a-zA-Z0-9_-]+', name):
        raise ValueError('更新记录无效。')
    path = store / name
    if path.resolve() != path:
        raise ValueError('更新记录目录无效。')
    return path


def recover(root):
    """Restore an interrupted file transaction before the launcher imports app code."""
    store = root / '.runtime' / 'version-update'
    pending = store / 'pending.json'
    if not pending.is_file():
        return
    store = update_store(root)
    try:
        if os.getenv('UTOPIA_UPDATE_CHILD') == pending_job(store).name:
            return
    except FileNotFoundError:
        if not pending.exists():
            return
        raise
    with exclusive(store):
        if not pending.is_file():
            return
        job = pending_job(store)
        with exclusive(job):
            plan = read_json(job / 'plan.json')
            rollback(root, job, plan)
            atomic_json(store / 'result.json', '上次更新中断，已保留原版本。')
            pending.unlink()
        shutil.rmtree(job)


def restart(plan, root, job):
    if plan['entry'] == 'zip':
        launch = 'Start-Windows.cmd' if os.name == 'nt' else 'Start-Mac.command'
        # A constant command string keeps cmd.exe away from user-supplied paths.
        command = ([os.environ['COMSPEC'], '/d', '/c', launch] if os.name == 'nt'
                   else ['/bin/sh', launch])
        command += ['--port', str(plan['port']), '--no-browser']
    elif plan['entry'] == 'launcher':
        command = [sys.executable, '-m', 'services.launcher', '--port', str(plan['port']), '--no-browser']
    else:
        command = [sys.executable, '-m', 'streamlit', 'run', str(root / 'utopia_phycyclus_app.py'),
                   *plan['options']]
    env = dict(os.environ)
    env.pop('UTOPIA_UPDATE_SUPERVISOR', None)
    env.pop('UTOPIA_UPDATE_ENTRY', None)
    env['UTOPIA_UPDATE_CHILD'] = job.name
    return subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL, env=env,
                            start_new_session=os.name != 'nt',
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def check_restart(process, port):
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f'启动进程已退出（{process.returncode}）。')
        try:
            with opener.open(f'http://127.0.0.1:{port}/_stcore/health', timeout=.5) as response:
                if response.read(64).strip() == b'ok':
                    return
        except OSError:
            pass
        time.sleep(.3)
    raise RuntimeError('新版启动超时。')


def stop_restart(process):
    if process is None or process.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run([str(Path(os.environ['SystemRoot']) / 'System32/taskkill.exe'),
                        '/PID', str(process.pid), '/T', '/F'], capture_output=True, check=True)
    else:
        import signal
        os.killpg(process.pid, signal.SIGTERM)
    process.wait(timeout=30)


def run_worker(root):
    store = update_store(root)
    job = pending_job(store)
    with exclusive(job):
        # Mark the handoff while the old app still owns its installation lock.
        # While idle, another launch sees the live job lock and cannot undo this update.
        (job / 'worker-ready').touch()
        sys.stdin.buffer.read()
        finish_worker(root, store, job)
    shutil.rmtree(job, ignore_errors=True)


def finish_worker(root, store, job):
    with exclusive(store):
        if pending_job(store) != job:
            raise RuntimeError('更新任务已被替换。')
        plan = read_json(job / 'plan.json')
        wait_for_supervisor(plan)
        process = None
        try:
            if plan['kind'] == 'git':
                preflight_git(root, plan['subject'], plan['commit'], plan['version'])
                if git(root, 'rev-parse', 'HEAD') != plan['previous']:
                    raise RuntimeError('源码在准备更新后发生了变化。')
                atomic_json(job / 'journal.json', [])
                git(root, 'merge', '--ff-only', '--no-overwrite-ignore', plan['commit'])
            else:
                apply_zip(root, job)
            process = restart(plan, root, job)
            check_restart(process, plan['port'])
            message = f"已更新至 {plan['version']}。"
        except Exception as error:
            stop_restart(process)
            rollback(root, job, plan)
            message = f'升级失败，已保留原版本。{error}'
            try:
                restart(plan, root, job)
            except OSError as restart_error:
                message += f' 请重新打开题库。{restart_error}'
        atomic_json(store / 'result.json', message)
        (store / 'pending.json').unlink()


def wait_for_supervisor(plan):
    marker = plan.get('supervisor')
    if not marker:
        return
    deadline = time.monotonic() + 120
    while Path(marker).is_file():
        if time.monotonic() > deadline:
            raise RuntimeError('启动器尚未完成退出维护，请重新打开题库。')
        time.sleep(.2)


if __name__ == '__main__':
    run_worker(Path(sys.argv[1]).resolve())
