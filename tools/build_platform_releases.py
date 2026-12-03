"""Build and verify the classic Windows, macOS and iPad-host packages from Git HEAD."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tempfile
import zipfile

if __package__:
    from . import release
else:
    import release


ROOT = release.ROOT
LAUNCHERS = 'tools/platform_launchers/'
WINDOWS = 'Start-Windows.cmd'
MACOS = 'Start-Mac.command'
PLATFORMS = {'windows': (WINDOWS,), 'macos': (MACOS,), 'ipad-host': (WINDOWS, MACOS)}
SUBJECTS = ('physics', 'math', 'chemistry')
GUIDE = 'docs/跨平台发布.md'
EMPTY_BANK = '# 本地题库\n\n请在工作台导入自己的题目。\n'.encode()


def git(*args, input_data=None):
    return subprocess.run(['git', *args], input=input_data, cwd=ROOT, check=True,
                          stdout=subprocess.PIPE).stdout


def read_release_sources():
    commit = git('rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
    launcher_paths = {LAUNCHERS + name for name in (WINDOWS, MACOS, 'launch.py', 'iPad.html')}
    required = set(release.FILES) | {GUIDE} | launcher_paths
    selected = {}
    # Resolve names and blobs from one immutable tree, including in detached CI checkouts.
    for entry in git('ls-tree', '-rz', commit).split(b'\0'):
        if not entry:
            continue
        metadata, raw_name = entry.split(b'\t', 1)
        name = raw_name.decode('utf-8')
        path = PurePosixPath(name)
        in_tree = any(name.startswith(folder + '/') and path.suffix in suffixes
                      for folder, suffixes in release.TREES.items())
        if name not in required and not in_tree:
            continue
        mode, kind, oid = metadata.split()
        if mode not in (b'100644', b'100755') or kind != b'blob' or '\\' in name or '..' in path.parts:
            raise ValueError(f'Invalid release source: {name}')
        selected[name] = oid
    missing = required.difference(selected)
    if missing:
        raise ValueError(f'Missing committed release inputs: {sorted(missing)}')

    # One Git process reads the exact bytes, independent of checkout line ending policies.
    ids = list(dict.fromkeys(selected.values()))
    stream = io.BytesIO(git('cat-file', '--batch', input_data=b'\n'.join(ids) + b'\n'))
    blobs = {}
    for oid in ids:
        actual, kind, size = stream.readline().split()
        if actual != oid or kind != b'blob':
            raise ValueError('Unexpected Git object in release inputs')
        blobs[oid] = stream.read(int(size))
        if len(blobs[oid]) != int(size) or stream.read(1) != b'\n':
            raise ValueError('Incomplete Git object in release inputs')
    sources = {name: blobs[oid] for name, oid in selected.items()}
    private = release.private_hashes()
    for name, data in sources.items():
        release.inspect_entry(name, data, private)

    subjects = [s for s in SUBJECTS if f'services/agent_skills/plugins/{s}-image-to-latex/SKILL.md' in required]
    if len(subjects) != 1:
        raise ValueError('Expected one subject-specific recognition skill in the branch release allowlist')
    version = sources['VERSION'].decode().strip()
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:[-.][a-zA-Z0-9.-]+)?', version):
        raise ValueError(f'Invalid release version: {version!r}')
    return commit, subjects[0], version, sources


def package_files(platform, subject, version, commit, sources):
    files = {name: data for name, data in sources.items() if not name.startswith(LAUNCHERS)}
    files['chapters/README.md'] = EMPTY_BANK
    files[LAUNCHERS + 'launch.py'] = sources[LAUNCHERS + 'launch.py']
    files['iPad.html'] = sources[LAUNCHERS + 'iPad.html']
    for launcher in PLATFORMS[platform]:
        data = sources[LAUNCHERS + launcher].replace(b'\r\n', b'\n')
        files[launcher] = data.replace(b'\n', b'\r\n') if launcher == WINDOWS else data
    manifest = {'subject': subject, 'version': version, 'platform': platform, 'commit': commit,
                'empty_bank': True, 'files': {name: release.digest(data) for name, data in sorted(files.items())}}
    files['release-manifest.json'] = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode()
    return files


def zip_mode(name):
    return stat.S_IFREG | (0o755 if name == MACOS else 0o644)


def write_archive(target, files):
    with zipfile.ZipFile(target, 'w') as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(f'{target.stem}/{name}')  # stable timestamp (1980-01-01)
            info.create_system = 3
            info.external_attr = zip_mode(name) << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)


def verify_archive(target, files):
    expected = {f'{target.stem}/{name}': name for name in files}
    with zipfile.ZipFile(target) as archive:
        if sorted(archive.namelist()) != sorted(expected):
            raise ValueError(f'Unexpected, duplicate or missing member in {target.name}')
        for info in archive.infolist():
            name = expected[info.filename]
            if archive.read(info) != files[name] or info.external_attr >> 16 != zip_mode(name):
                raise ValueError(f'Incorrect contents or permissions: {target.name}/{name}')


def run(output=None, verify=False):
    commit, subject, version, sources = read_release_sources()
    output = output or ROOT / 'dist' / 'platform-releases' / subject / version
    if not verify:
        output.mkdir(exist_ok=True, parents=True)
    # The checksum file becomes visible only after all three archives pass verification.
    with (nullcontext(output) if verify else tempfile.TemporaryDirectory(dir=output)) as stage:
        sums = []
        names = []
        for platform in PLATFORMS:
            name = f'Utopia-{subject}-{version}-{platform}.zip'
            target = Path(stage) / name
            files = package_files(platform, subject, version, commit, sources)
            if not verify:
                write_archive(target, files)
            verify_archive(target, files)
            sums.append(f'{release.digest(target.read_bytes())}  {name}\n')
            names.append(name)
        checksums = ''.join(sums).encode()
        if verify:
            if (output / 'SHA256SUMS.txt').read_bytes() != checksums:
                raise ValueError(f'Checksum mismatch: {output / "SHA256SUMS.txt"}')
        else:
            (Path(stage) / 'SHA256SUMS.txt').write_bytes(checksums)
            for name in [*names, 'SHA256SUMS.txt']:
                os.replace(Path(stage) / name, output / name)
    print(f'Verified {subject} {version} ({commit[:12]}) Windows, macOS and iPad-host: {output}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Directory for the three ZIPs and SHA256SUMS.txt')
    parser.add_argument('--verify', action='store_true', help='Check existing artifacts against Git HEAD')
    args = parser.parse_args()
    run(args.output, args.verify)
