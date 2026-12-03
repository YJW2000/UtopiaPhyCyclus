"""Discover published subject releases and stage classic workbench updates."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
import zipfile

from services import classic_update_apply as apply


REPO = 'YJW2000/UtopiaPhyCyclus'
API = 'https://api.github.com/repos/' + REPO
WEB = 'https://github.com/' + REPO
VERSION = r'(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)'
COMMIT = r'[0-9a-f]{40}'


@dataclass(frozen=True)
class Installation:
    subject: str
    version: str
    kind: str
    platform: str


@dataclass(frozen=True)
class Release:
    tag: str
    version: str
    published: str
    notes: str
    digest: str | None
    asset: str
    size: int = 0

    @property
    def page(self):
        return f'{WEB}/releases/tag/{self.tag}'


def installation(root):
    root = Path(root).resolve()
    manifest = root / 'release-manifest.json'
    data = apply.read_json(manifest) if manifest.is_file() else {}
    subject = data.get('subject')
    if subject not in apply.BRANCHES:
        plugins = root / 'services/agent_skills/plugins'
        subjects = [key for key in apply.BRANCHES if (plugins / (key + '-image-to-latex') / 'SKILL.md').is_file()]
        if len(subjects) != 1:
            raise ValueError('无法确认本机学科。')
        subject = subjects[0]
    version = (root / 'VERSION').read_text(encoding='utf-8').strip()
    if not re.fullmatch(VERSION, version):
        raise ValueError('本机 VERSION 不是有效的三段版本号。')
    platform = {'win32': 'windows', 'darwin': 'macos'}.get(sys.platform, sys.platform)
    if getattr(sys, 'frozen', False) or (root / 'UtopiaPhyCyclus.exe').is_file():
        kind = 'frozen'
    elif (root / '.git').exists():
        kind = 'git'
    elif data.get('platform') == platform and platform in ('windows', 'macos') and isinstance(data.get('files'), dict):
        kind = 'zip'
    else:
        kind = 'manual'
    return Installation(subject, version, kind, platform)


def request(url, *, timeout=6):
    return urlopen(Request(url, headers={'User-Agent': 'UtopiaCyclus-version-check',
                                        'Accept': 'application/vnd.github+json'}), timeout=timeout)


def api_json(route):
    with request(API + route) as response:
        return json.load(response)


def version_key(version):
    return tuple(int(part) for part in version.split('.'))


def check_release(local):
    newest = None
    page = 1
    while True:
        releases = api_json(f'/releases?per_page=100&page={page}')
        if not isinstance(releases, list):
            raise ValueError('GitHub 返回了无效的发行列表。')
        for item in releases:
            tag = item.get('tag_name', '')
            match = re.fullmatch(local.subject + '-v(' + VERSION + ')', tag)
            if not match or item.get('draft') or item.get('prerelease') or not item.get('published_at'):
                continue
            version = match[1]
            if newest and version_key(version) <= version_key(newest.version):
                continue
            if local.kind == 'frozen':
                product = {'physics': 'UtopiaPhyCyclus', 'math': 'UtopiaMath', 'chemistry': 'UtopiaChem'}[local.subject]
                name = f'{product}-Desktop-Preview-{version}-windows-x64.exe'
            else:
                name = f'Utopia-{local.subject}-{version}-{local.platform}.zip'
            url = f'{WEB}/releases/download/{tag}/{name}'
            assets = [asset for asset in item.get('assets', []) if asset.get('name') == name
                      and asset.get('state') == 'uploaded' and asset.get('browser_download_url') == url]
            digest = assets[0].get('digest') if len(assets) == 1 else None
            digest = digest if re.fullmatch(r'sha256:[0-9a-f]{64}', digest or '') else None
            if local.kind in ('zip', 'frozen') and not digest:
                continue
            size = int(assets[0].get('size') or 0) if len(assets) == 1 else 0
            newest = Release(tag, version, item['published_at'], item.get('body') or '',
                             digest, name, size)
        if len(releases) < 100:
            return newest
        page += 1


def release_commit(tag):
    obj = api_json('/git/ref/tags/' + tag)['object']
    for _ in range(5):
        if not re.fullmatch(COMMIT, obj.get('sha', '')):
            break
        if obj['type'] == 'commit':
            return obj['sha']
        if obj['type'] != 'tag':
            break
        obj = api_json('/git/tags/' + obj['sha'])['object']
    raise ValueError('发行标签没有指向有效的提交。')


def unpack(archive, stage, local, release, commit):
    prefix = release.asset[:-4] + '/'
    stage.mkdir()
    names = set()
    with zipfile.ZipFile(archive) as bundle:
        for info in bundle.infolist():
            if not info.filename.startswith(prefix):
                raise ValueError('更新包目录与本机安装不符。')
            name = apply.safe_name(info.filename[len(prefix):])
            mode = info.external_attr >> 16
            if name.casefold() in names or stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                raise ValueError(f'更新包包含重复路径或非常规文件：{name}')
            names.add(name.casefold())
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as source, path.open('xb') as target:
                shutil.copyfileobj(source, target)
            if name == 'Start-Mac.command':
                path.chmod(0o755)
    manifest = apply.read_json(stage / 'release-manifest.json')
    expected = {'platform': local.platform, 'subject': local.subject, 'version': release.version, 'commit': commit}
    if any(manifest.get(k) != v for k, v in expected.items()):
        raise ValueError('更新包的学科、平台、版本或提交不符。')
    apply.manifest_files(stage)
    if names != {n.casefold() for n in manifest['files']} | {'release-manifest.json'}:
        raise ValueError('归档文件与更新清单不符。')
    for name, digest in manifest['files'].items():
        if apply.sha256(stage / name) != digest:
            raise ValueError(f'文件内容校验失败：{name}')
    if (stage / 'VERSION').read_text(encoding='utf-8').strip() != release.version:
        raise ValueError('更新包 VERSION 校验失败。')


def start_update(root, release, port, options, progress=None):
    root = Path(root).resolve()
    local = installation(root)
    if (release.tag != f'{local.subject}-v{release.version}' or not re.fullmatch(VERSION, release.version)
            or version_key(local.version) >= version_key(release.version) or local.kind not in ('git', 'zip')):
        raise ValueError('当前安装不适用此自动更新。')
    commit = release_commit(release.tag)
    store = apply.update_store(root)
    with apply.exclusive(store):
        if (store / 'pending.json').exists():
            raise RuntimeError('已有更新正在等待重启。')
        job = Path(tempfile.mkdtemp(prefix='job-', dir=store))
        try:
            plan = {'kind': local.kind, 'subject': local.subject, 'version': release.version, 'commit': commit,
                    'port': int(port), 'entry': 'zip' if local.kind == 'zip' else os.getenv('UTOPIA_UPDATE_ENTRY', 'direct'),
                    'options': options, 'supervisor': os.getenv('UTOPIA_UPDATE_SUPERVISOR')}
            if local.kind == 'git':
                apply.git(root, 'fetch', '--no-tags', WEB + '.git', 'refs/tags/' + release.tag)
                if apply.git(root, 'rev-parse', 'FETCH_HEAD^{commit}') != commit:
                    raise ValueError('从 Git 取回的提交与发行标签不符。')
                apply.preflight_git(root, local.subject, commit, release.version)
                plan['previous'] = apply.git(root, 'rev-parse', 'HEAD')
            else:
                if release.asset != f'Utopia-{local.subject}-{release.version}-{local.platform}.zip' or not release.digest:
                    raise ValueError('该发行版缺少适用于此安装的已校验 ZIP。')
                archive = job / 'update.zip'
                with request(f'{WEB}/releases/download/{release.tag}/{release.asset}', timeout=60) as source, archive.open('xb') as out:
                    received = 0
                    for block in iter(lambda: source.read(1024 * 1024), b''):
                        out.write(block)
                        received += len(block)
                        if progress:
                            progress(received, release.size)
                if release.size and received != release.size:
                    raise ValueError('下载长度与 GitHub 发行记录不符。')
                if 'sha256:' + apply.sha256(archive) != release.digest:
                    raise ValueError('下载包的 SHA-256 校验失败。')
                unpack(archive, job / 'stage', local, release, commit)
                apply.zip_changes(root, job / 'stage')
                archive.unlink()
            apply.atomic_json(job / 'plan.json', plan)
            worker = job / 'apply.py'
            shutil.copyfile(apply.__file__, worker)
            apply.atomic_json(store / 'pending.json', job.name)
            with (store / 'worker.log').open('w', encoding='utf-8') as log:
                proc = subprocess.Popen([sys.executable, '-I', str(worker), str(root)], cwd=store,
                                        stdin=subprocess.PIPE, stdout=log, stderr=log,
                                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                                        start_new_session=os.name != 'nt')
                deadline = time.monotonic() + 10
                while not (job / 'worker-ready').exists():
                    if proc.poll() is not None or time.monotonic() > deadline:
                        proc.kill()
                        proc.wait(timeout=5)
                        proc.stdin.close()
                        raise RuntimeError('更新助手未能启动。')
                    time.sleep(.05)
        except Exception:
            (store / 'pending.json').unlink(missing_ok=True)
            shutil.rmtree(job, ignore_errors=True)
            raise
    # Keep stdin open until the server process really exits.
    _workers.append(proc)


_workers = []
