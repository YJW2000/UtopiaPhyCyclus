import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
import zipfile

from services import classic_update as update
from services import classic_update_apply as apply


def digest(data):
    return hashlib.sha256(data).hexdigest()


def package(version, software=b'code', extra=None):
    files = {'VERSION': version.encode(), 'services/example.py': software,
             'chapters/README.md': b'empty bank', 'Start-Mac.command': b'#!/bin/sh\n'}
    files.update(extra or {})
    manifest = {'files': {n: digest(v) for n, v in files.items()}, 'subject': 'physics',
                'platform': 'macos', 'version': version, 'commit': 'a' * 40}
    files['release-manifest.json'] = json.dumps(manifest).encode()
    return files


def put(directory, files):
    for name, content in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def archive(path, prefix, files):
    with zipfile.ZipFile(path, 'w') as output:
        for name, data in files.items():
            output.writestr(prefix + '/' + name, data)


class ClassicUpdates(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve() / '含 空格'
        self.root.mkdir()
        self.job = apply.update_store(self.root) / 'job-example'
        self.job.mkdir()
        self.stage = self.job / 'stage'
        self.local = update.Installation('physics', '1.2.0', 'zip', 'macos')
        self.release = update.Release('physics-v1.2.1', '1.2.1', '2026-12-01', 'notes',
                                      'sha256:' + 'c' * 64, 'Utopia-physics-1.2.1-macos.zip')
        self.plan = {'kind': 'zip', 'version': '1.2.1', 'port': 8501, 'entry': 'zip', 'options': []}

    def test_selects_highest_published_stable_subject_after_pagination(self):
        def entry(tag, **kwargs):
            version = tag.split('-v')[-1]
            name = f'Utopia-physics-{version}-macos.zip'
            asset = {'name': name, 'state': 'uploaded', 'digest': 'sha256:' + 'c' * 64,
                     'browser_download_url': f'{update.WEB}/releases/download/{tag}/{name}'}
            return {'tag_name': tag, 'published_at': '2026-12-01', 'assets': [asset], **kwargs}
        pages = [[entry('math-v9.0.0')] * 98 + [entry('physics-v1.2.2'), entry('physics-v9.9.9', draft=True)],
                 [entry('physics-v1.2.10'), entry('physics-v8.0.0', prerelease=True),
                  entry('physics-v2.0.0', assets=[]), entry('v1.2.0-desktop.21')]]
        with patch.object(update, 'api_json', side_effect=pages):
            newest = update.check_release(self.local)
        self.assertEqual(newest.version, '1.2.10')
        self.assertEqual(newest.digest, self.release.digest)

    def test_checksums_manifest_subject_and_tag_commit(self):
        zip_path = self.job / 'new.zip'
        files = package('1.2.1')
        archive(zip_path, self.release.asset[:-4], files)
        update.unpack(zip_path, self.stage, self.local, self.release, 'a' * 40)
        self.assertEqual((self.stage / 'VERSION').read_bytes(), b'1.2.1')
        if os.name != 'nt':
            self.assertTrue((self.stage / 'Start-Mac.command').stat().st_mode & stat.S_IXUSR)
        with self.assertRaisesRegex(ValueError, '提交'):
            update.unpack(zip_path, self.job / 'bad-commit', self.local, self.release, 'b' * 40)
        files['services/example.py'] = b'changed'
        archive(zip_path, self.release.asset[:-4], files)
        with self.assertRaisesRegex(ValueError, '校验失败'):
            update.unpack(zip_path, self.job / 'bad-hash', self.local, self.release, 'a' * 40)

    def test_bad_download_never_stops_server(self):
        with patch.object(update, 'installation', return_value=self.local), \
                patch.object(update, 'release_commit', return_value='a' * 40), \
                patch.object(update, 'request', return_value=io.BytesIO(b'corrupt')), \
                patch.object(subprocess, 'Popen') as spawn:
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                update.start_update(self.root, self.release, 8501, [])
            spawn.assert_not_called()
        self.assertFalse((self.job.parent / 'pending.json').exists())

    def test_user_data_unchanged_and_journal_restores_all_versions(self):
        put(self.root, package('1.2.0', extra={'services/obsolete.py': b'old'}))
        put(self.root, {'chapters/README.md': b'private readme', 'chapters/题 相关图/a.png': b'picture',
                        '.env': b'personal', 'utils/question_index.sqlite3': b'database'})
        put(self.stage, package('1.2.1', b'new', extra={'services/created.py': b'created',
                                                        'chapters/README.md': b'changed'}))
        apply.apply_zip(self.root, self.job)
        self.assertEqual((self.root / 'services/example.py').read_bytes(), b'new')
        self.assertFalse((self.root / 'services/obsolete.py').exists())
        self.assertEqual((self.root / '.env').read_bytes(), b'personal')
        self.assertEqual((self.root / 'chapters/README.md').read_bytes(), b'private readme')
        self.assertEqual((self.root / 'chapters/题 相关图/a.png').read_bytes(), b'picture')
        self.assertEqual((self.root / 'utils/question_index.sqlite3').read_bytes(), b'database')
        apply.atomic_json(self.job / 'plan.json', self.plan)
        apply.atomic_json(self.job.parent / 'pending.json', self.job.name)
        apply.recover(self.root)
        self.assertEqual((self.root / 'services/example.py').read_bytes(), b'code')
        self.assertEqual((self.root / 'services/obsolete.py').read_bytes(), b'old')
        self.assertFalse((self.root / 'services/created.py').exists())
        self.assertFalse((self.job.parent / 'pending.json').exists())

    def test_conflicting_user_edit_and_new_name_collision_abort(self):
        put(self.root, package('1.2.0'))
        put(self.stage, package('1.2.1', b'new', extra={'services/extra.py': b'official'}))
        for name in ('services/example.py', 'services/extra.py'):
            with self.subTest(name=name):
                local_file = self.root / name
                local_file.write_bytes(b'custom')
                with self.assertRaisesRegex(ValueError, '本地改动'):
                    apply.apply_zip(self.root, self.job)
                self.assertEqual(local_file.read_bytes(), b'custom')
                local_file.write_bytes(b'code')
        self.assertEqual((self.root / 'VERSION').read_bytes(), b'1.2.0')

    def test_rejects_path_escape_and_nonsafe_portable_paths(self):
        for name in ('../sensitive', '/absolute', 'C:/test', 'services/aux.py', 'a//b', 'a\\b'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                apply.safe_name(name)
        for name in ('.env', 'chapters/abc.tex', 'utils/题库索引表.csv', '.runtime/session',
                     '.streamlit/secrets.toml', 'Test Paper Group/导出文件/a.tex', 'utils/index.sqlite3-wal'):
            self.assertFalse(apply.software_file(name))

    def test_new_server_failing_health_check_restores_old_and_restarts(self):
        put(self.root, package('1.2.0'))
        put(self.stage, package('1.2.1', b'new'))
        apply.atomic_json(self.job / 'plan.json', self.plan)
        apply.atomic_json(self.job.parent / 'pending.json', self.job.name)
        versions = []

        def start(plan, root, job):
            versions.append((root / 'VERSION').read_text())

        with patch.object(sys, 'stdin') as stdin, patch.object(apply, 'restart', side_effect=start), \
                patch.object(apply, 'check_restart', side_effect=RuntimeError('failed')):
            stdin.buffer.read.return_value = b''
            apply.run_worker(self.root)
        self.assertEqual(versions, ['1.2.1', '1.2.0'])
        self.assertEqual((self.root / 'VERSION').read_text(), '1.2.0')
        self.assertIn('失败', apply.read_json(self.job.parent / 'result.json'))

    def test_detached_worker_waits_for_exit_and_launches_verified_version(self):
        # Exercise the actual worker and native ZIP launcher, without requiring Streamlit in CI.
        server = """from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import TCPServer
import sys
import time
class Handle(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != '/_stcore/health':
            self.send_error(404)
            return
        Path('served-version').write_text(Path('VERSION').read_text())
        self.send_response(200)
        self.send_header('Content-Length', '2')
        self.end_headers()
        self.wfile.write(b'ok')
with TCPServer(('127.0.0.1', int(sys.argv[1])), Handle) as server:
    server.timeout = .1
    deadline = time.monotonic() + 60
    Path('fixture-listening').touch()
    while not Path('fixture-stop').exists() and time.monotonic() < deadline:
        server.handle_request()
Path('fixture-stopped').touch()
"""
        if os.name == 'nt':
            launchers = {'Start-Windows.cmd': f'@echo off\r\n"{sys.executable}" server.py %2\r\n'.encode()}
        else:
            import shlex
            launchers = {'Start-Mac.command': f'#!/bin/sh\nexec {shlex.quote(sys.executable)} server.py "$2"\n'.encode()}
        launchers['server.py'] = server.encode()
        put(self.root, package('1.2.0', extra=launchers))
        put(self.stage, package('1.2.1', b'new', extra=launchers))
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        apply.atomic_json(self.job / 'plan.json', {**self.plan, 'port': port})
        apply.atomic_json(self.job.parent / 'pending.json', self.job.name)
        worker = self.job / 'worker.py'
        shutil.copyfile(apply.__file__, worker)
        # The relaunched application outlives the worker and inherits its output.
        # Waiting on a pipe shared with that application would also wait for it to exit.
        log = self.job.parent / 'fixture.log'
        with log.open('wb') as output:
            process = subprocess.Popen([sys.executable, '-I', str(worker), str(self.root)],
                                       cwd=self.job.parent, stdin=subprocess.PIPE,
                                       stdout=output, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + 10
                while not (self.job / 'worker-ready').exists():
                    if process.poll() is not None or time.monotonic() >= deadline:
                        self.fail('Worker did not reach its handoff: ' + log.read_text(errors='replace'))
                    time.sleep(.05)
                self.assertEqual((self.root / 'VERSION').read_text(), '1.2.0')
                process.stdin.close()
                try:
                    process.wait(timeout=45)
                except subprocess.TimeoutExpired:
                    self.fail('Worker did not finish; listener started='
                              + str((self.root / 'fixture-listening').exists()) + '\n'
                              + log.read_text(errors='replace'))
                self.assertEqual(process.returncode, 0, log.read_text(errors='replace'))
                self.assertEqual(apply.read_json(self.job.parent / 'result.json'), '已更新至 1.2.1。')
                self.assertEqual((self.root / 'served-version').read_text(), '1.2.1')
            finally:
                process.stdin.close()
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
                (self.root / 'fixture-stop').touch()
                deadline = time.monotonic() + 5
                while ((self.root / 'fixture-listening').exists()
                       and not (self.root / 'fixture-stopped').exists() and time.monotonic() < deadline):
                    time.sleep(.05)

    def test_git_preflight_rejects_dirty_and_nonfastforward(self):
        def git(*args):
            return subprocess.check_output(['git', '-c', 'user.name=Tester', '-c', 'user.email=test@example.org',
                                            *args], cwd=self.root).decode().strip()
        git('init', '--initial-branch=main')
        (self.root / 'VERSION').write_text('1.2.0')
        git('add', 'VERSION')
        git('commit', '-m', 'initial')
        old = git('rev-parse', 'HEAD')
        (self.root / 'VERSION').write_text('1.2.1')
        git('add', 'VERSION')
        git('commit', '-m', 'next')
        new = git('rev-parse', 'HEAD')
        git('switch', '-c', 'next-release')
        git('branch', '-f', 'main', old)
        git('switch', 'main')
        apply.preflight_git(self.root, 'physics', new, '1.2.1')
        put(self.root, {'chapters/私人题.tex': b'teacher question'})
        plan = {**self.plan, 'kind': 'git', 'subject': 'physics', 'commit': new, 'previous': old}
        apply.atomic_json(self.job / 'plan.json', plan)
        apply.atomic_json(self.job.parent / 'pending.json', self.job.name)
        booted = []
        with patch.object(sys, 'stdin'), \
                patch.object(apply, 'restart', side_effect=lambda *args: booted.append(git('rev-parse', 'HEAD'))), \
                patch.object(apply, 'check_restart', side_effect=RuntimeError('unhealthy')):
            apply.run_worker(self.root)
        self.assertEqual(booted, [new, old])
        self.assertEqual((self.root / 'chapters/私人题.tex').read_bytes(), b'teacher question')
        (self.root / 'VERSION').write_text('edit')
        with self.assertRaisesRegex(ValueError, '未提交'):
            apply.preflight_git(self.root, 'physics', new, '1.2.1')
        git('add', 'VERSION')
        git('commit', '-m', 'diverged')
        with self.assertRaises(RuntimeError):
            apply.preflight_git(self.root, 'physics', new, '1.2.1')
