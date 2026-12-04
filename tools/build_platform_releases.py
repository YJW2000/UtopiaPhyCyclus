"""Build the desktop workbenches and offline iPad app playground from Git HEAD."""
from __future__ import annotations

import argparse
import ast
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
PLATFORMS = ('windows', 'macos', 'ipad')
SUBJECTS = {'physics': '物理', 'math': '数学', 'chemistry': '化学'}
GUIDE = 'docs/跨平台发布.md'
EMPTY_BANK = '# 本地题库\n\n请在工作台导入自己的题目。\n'.encode()
PLAYGROUND_MANIFEST = 'ios/PlaygroundManifest.swift'
IOS_FILES = {'ios/App/UtopiaBankApp.swift', 'ios/App/BankViews.swift', 'ios/App/BankStore.swift',
             'ios/App/QuestionEditor.swift', 'ios/App/LocalPaper.swift', 'ios/App/BankBackup.swift',
             'ios/App/OfflineIntake.swift', 'ios/App/BankUpdates.swift'}
HOST_PATHS = {GUIDE, '.streamlit/config.toml', 'LICENSE', 'NOTICE.md', 'COPYING-AGPL-3.0',
              'THIRD_PARTY_NOTICES.md', 'dependency-sources.json', 'VERSION', 'env.example',
              'requirements.txt', 'utopia_phycyclus_app.py', 'UtopiaPhyCyclus_book.cls', 'ocr_prompt.txt',
              'tools/portable_entry.py', 'diagnostics/jfk.wav', 'diagnostics/README.md',
              'fig/UtopiaPhyCyclus_sisyphus_icon.ico'}
HOST_FOLDERS = ('services/', 'utils/', 'static/', 'licenses/', 'Test Paper Group/主题模板/',
                '.agents/skills/utopia-lab-tikz/')


def git(*args, input_data=None):
    return subprocess.run(['git', *args], input=input_data, cwd=ROOT, check=True,
                          stdout=subprocess.PIPE).stdout


def read_release_sources():
    commit = git('rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
    launcher_paths = {LAUNCHERS + name for name in (WINDOWS, MACOS, 'launch.py', 'bootstrap-windows.ps1')}
    required = set(release.FILES) | {GUIDE, 'utils/core_config.py', PLAYGROUND_MANIFEST} | launcher_paths | IOS_FILES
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
        if name.startswith('ios/') and PurePosixPath(name).suffix in {'.swift', '.pbxproj', '.xcscheme'}:
            # Apply the existing text credential scan to Swift/Xcode file types as well.
            release.inspect_entry(name + '.txt', data, private)

    subjects = [s for s in SUBJECTS if f'services/agent_skills/plugins/{s}-image-to-latex/SKILL.md' in required]
    if len(subjects) != 1:
        raise ValueError('Expected one subject-specific recognition skill in the branch release allowlist')
    version = sources['VERSION'].decode().strip()
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:[-.][a-zA-Z0-9.-]+)?', version):
        raise ValueError(f'Invalid release version: {version!r}')
    return commit, subjects[0], version, sources


def read_chapters(sources):
    # Read literal chapter names without executing the app or loading its .env.
    module = ast.parse(sources['utils/core_config.py'])
    if any(isinstance(node, ast.ImportFrom) and node.module == 'utils.subject_catalog'
           and any(alias.name == 'SUBJECTS' for alias in node.names) for node in module.body):
        module = ast.parse(sources['utils/subject_catalog.py'])
    chapters = next((ast.literal_eval(node.value) for node in module.body
                     if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name)
                     and target.id == 'SUBJECTS' for target in node.targets)), None)
    if not isinstance(chapters, list) or not all(isinstance(name, str) and name.strip() for name in chapters):
        raise ValueError('Expected a literal list of branch chapter names in SUBJECTS')
    if len(set(chapters)) != len(chapters) or '未分类' not in chapters:
        raise ValueError('Chapter names must be unique and include 未分类')
    return chapters


def ipad_files(subject, version, sources):
    files = {name: sources[name] for name in (GUIDE, 'LICENSE', 'NOTICE.md', 'VERSION')}
    display_name = f'乌托邦高中{SUBJECTS[subject]}题库助手'
    config = {'subject': subject, 'displayName': display_name, 'version': version, 'chapters': read_chapters(sources)}
    package = f'Utopia-{subject}.swiftpm/'
    files[package + 'App/BankConfig.json'] = (json.dumps(config, ensure_ascii=False, indent=2) + '\n').encode()
    manifest = sources[PLAYGROUND_MANIFEST].decode()
    if re.search(r'\.\s*(?:package|binaryTarget)\s*\(', manifest):
        raise ValueError('The offline app playground must have no external package or binary dependencies')
    manifest, ids = re.subn(r'org\.utopiacyclus\.bank\.(?:physics|math|chemistry)\b',
                            'org.utopiacyclus.bank.' + subject, manifest)
    manifest, titles = re.subn(r'乌托邦高中(?:物理|数学|化学)题库助手', display_name, manifest)
    manifest, versions = re.subn(r'displayVersion: "[^"\n]+"', f'displayVersion: "{version}"', manifest)
    if not ids or not titles or versions != 1:
        raise ValueError(f'Missing or ambiguous app metadata in {PLAYGROUND_MANIFEST}')
    for name in IOS_FILES:
        files[package + name.removeprefix('ios/')] = sources[name]
    files[package + 'Package.swift'] = manifest.encode()
    return files


def package_files(platform, subject, version, commit, sources):
    if platform == 'ipad':
        files = ipad_files(subject, version, sources)
    else:
        # The UI reads the 256px ICO fallback at 192px. The 1254px PNG and README
        # illustrations are only needed in the source checkout.
        files = {name: data for name, data in sources.items() if name in HOST_PATHS or name.startswith(HOST_FOLDERS)}
        files['chapters/README.md'] = EMPTY_BANK
        files[LAUNCHERS + 'launch.py'] = sources[LAUNCHERS + 'launch.py']
        if platform == 'windows':
            helper = LAUNCHERS + 'bootstrap-windows.ps1'
            files[helper] = sources[helper]
        launcher = WINDOWS if platform == 'windows' else MACOS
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
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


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
    print(f'Verified {subject} {version} ({commit[:12]}) Windows, macOS and native iPad project: {output}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Directory for the three ZIPs and SHA256SUMS.txt')
    parser.add_argument('--verify', action='store_true', help='Check existing artifacts against Git HEAD')
    args = parser.parse_args()
    run(args.output, args.verify)
