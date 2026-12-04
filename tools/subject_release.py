"""Select a subject release on a VERSION bump and publish its verified CI artifacts."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile


BRANCHES = {'main': 'physics', 'codex/math-bank': 'math', 'codex/chemistry-bank': 'chemistry'}
PRODUCTS = {'physics': 'UtopiaPhyCyclus', 'math': 'UtopiaMath', 'chemistry': 'UtopiaChem'}
TITLES = {'physics': '物理', 'math': '数学', 'chemistry': '化学'}
PLATFORMS = ('windows', 'macos', 'ipad')
SUMS = 'SHA256SUMS.txt'


def command(*args):
    return subprocess.check_output(args, text=True, encoding='utf-8').strip()


def version_number(value):
    if not re.fullmatch(r'(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)', value):
        raise ValueError(f'Expected a numeric MAJOR.MINOR.PATCH in VERSION: {value!r}')
    return tuple(map(int, value.split('.')))


def release_tag(branch, before, after):
    if before == after:
        return None
    if version_number(after) <= version_number(before):
        raise ValueError(f'VERSION must increase: {before} -> {after}')
    return f'{BRANCHES[branch]}-v{after}'


def select_release():
    branch = os.environ['GITHUB_REF_NAME']
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text(encoding='utf-8'))
    trigger = os.environ['GITHUB_EVENT_NAME']
    if trigger == 'workflow_dispatch' and str(event.get('inputs', {}).get('release_current', False)).lower() != 'true':
        return
    if branch not in BRANCHES or os.environ['GITHUB_REF_TYPE'] != 'branch':
        raise ValueError('Only the three subject branches can publish a release')
    version = command('git', 'show', 'HEAD:VERSION')
    if trigger == 'workflow_dispatch':
        version_number(version)
        tag = f'{BRANCHES[branch]}-v{version}'
    elif trigger == 'push':
        before = event['before']
        if not re.fullmatch(r'[0-9a-f]{40}', before):
            raise ValueError('Missing push base commit')
        tag = release_tag(branch, command('git', 'show', f'{before}:VERSION'), version)
    else:
        raise ValueError('Unsupported release trigger')
    if tag:
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
            print(f'tag={tag}\nsubject={BRANCHES[branch]}\nversion={version}', file=output)


def file_digest(path):
    with path.open('rb') as stream:
        return 'sha256:' + hashlib.file_digest(stream, 'sha256').hexdigest()


def prepare_assets(directory, subject, version, commit):
    assets = []
    for platform in PLATFORMS:
        path = directory / f'Utopia-{subject}-{version}-{platform}.zip'
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read(f'{path.stem}/release-manifest.json'))
            expected = {'subject': subject, 'platform': platform, 'version': version, 'commit': commit}
            if any(manifest.get(key) != value for key, value in expected.items()):
                raise ValueError(f'Incorrect build identity: {path.name}')
        assets.append(path)
    assets.extend((directory / f'{PRODUCTS[subject]}-Desktop-Preview-{version}-windows-x64.exe',
                   directory / 'THIRD_PARTY_NOTICES.txt'))
    if any(path.stat().st_size == 0 for path in assets):
        raise ValueError('Empty release asset')
    sums = {path.name: file_digest(path) for path in assets}
    checksums = directory / SUMS
    checksums.write_bytes(''.join(f'{digest[7:]}  {name}\n' for name, digest in sorted(sums.items())).encode())
    sums[SUMS] = file_digest(checksums)
    return sums


def get_release(tag):
    result = subprocess.run(['gh', 'release', 'view', tag, '--json', 'apiUrl', '--jq', '.apiUrl'],
                            capture_output=True, text=True, encoding='utf-8')
    if result.returncode and 'release not found' in result.stderr.lower():
        return None
    result.check_returncode()
    return json.loads(command('gh', 'api', result.stdout.strip()))


def remote_tag(tag):
    ref = f'refs/tags/{tag}'
    lines = command('git', 'ls-remote', 'origin', ref, ref + '^{}').splitlines()
    refs = {name: sha for sha, name in (line.split() for line in lines)}
    return refs.get(ref + '^{}', refs.get(ref))


def newer_release(subject, version):
    endpoint = f'repos/{os.environ["GITHUB_REPOSITORY"]}/releases?per_page=100'
    tags = command('gh', 'api', endpoint, '--paginate', '--jq',
                   '.[] | select(.draft == false and .prerelease == false) | .tag_name')
    current = version_number(version)
    for tag in tags.splitlines():
        match = re.fullmatch(rf'{subject}-v((?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){{2}})', tag)
        if match and version_number(match[1]) > current:
            return tag
    return None


def uploaded_digests(release):
    return {asset['name']: asset['digest'] for asset in release['assets'] if asset['state'] == 'uploaded'}


def verify_public_downloads(release):
    """Check the same anonymous download links used by a new visitor."""
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / 'download'
        for asset in release['assets']:
            subprocess.run(['curl', '--fail', '--location', '--silent', '--show-error',
                            '--retry', '3', '--retry-all-errors', '--max-time', '600',
                            '--output', str(target), asset['browser_download_url']], check=True)
            if target.stat().st_size != asset['size'] or file_digest(target) != asset['digest']:
                raise ValueError(f'Public download differs from the released asset: {asset["name"]}')
            print(f'Public download verified: {asset["name"]} ({asset["size"]} bytes)', flush=True)


def verify_published(release, names):
    uploaded = uploaded_digests(release)
    if set(uploaded) != set(names):
        raise ValueError('Published release is missing expected assets or contains extra files')
    # Rebuilding the NSIS exe can change its timestamp. Compare a published release
    # against its own checksums instead of replacing previously published bytes.
    with tempfile.TemporaryDirectory() as temp:
        command('gh', 'release', 'download', release['tag_name'], '-p', SUMS, '-D', temp)
        checksums = Path(temp) / SUMS
        expected = {name: 'sha256:' + digest for digest, name in
                    (line.split('  ', 1) for line in checksums.read_text().splitlines())}
        expected[SUMS] = file_digest(checksums)
        if expected != uploaded:
            raise ValueError('Published assets do not match their checksum manifest')


def publish(directory):
    subject, version, commit = (os.environ[key] for key in ('SUBJECT', 'VERSION', 'GITHUB_SHA'))
    version_number(version)
    tag = f'{subject}-v{version}'
    if subject != BRANCHES[os.environ['GITHUB_REF_NAME']] or commit != command('git', 'rev-parse', 'HEAD'):
        raise ValueError('Release subject or commit does not match the checkout')
    sums = prepare_assets(directory, subject, version, commit)
    if remote_tag(tag) not in (None, commit):
        raise ValueError(f'Tag {tag} already points to another commit')
    release = get_release(tag)
    if release and (release['tag_name'] != tag or release['target_commitish'] != commit):
        raise ValueError('Existing release belongs to another commit')
    if release and not release['draft']:
        if remote_tag(tag) != commit:
            raise ValueError('Published tag does not match the built commit')
        verify_published(release, sums)
        verify_public_downloads(release)
        return
    newer = newer_release(subject, version)
    if newer:
        print(f'Skipped {tag}: {newer} has already been published for this subject.')
        return
    if release is None:
        event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text(encoding='utf-8'))
        revision = [f'{event["before"]}..{commit}'] if os.environ['GITHUB_EVENT_NAME'] == 'push' else ['-5', commit]
        notes = command('git', 'log', '--format=- %s (%h)', *revision)
        with tempfile.TemporaryDirectory() as temp:
            body = Path(temp) / 'notes.md'
            body.write_text(f'乌托邦高中{TITLES[subject]}题库助手 {version}\n\n{notes}\n', encoding='utf-8')
            command('gh', 'release', 'create', tag, '--target', commit, '--draft', '--latest=false',
                    '--title', f'高中{TITLES[subject]}题库助手 {version}', '--notes-file', str(body))
        release = get_release(tag)
    if not release['draft'] or release['tag_name'] != tag or release['target_commitish'] != commit:
        raise ValueError('Expected the unpublished draft for this exact commit')
    if set(asset['name'] for asset in release['assets']) - sums.keys():
        raise ValueError('Draft contains unexpected assets')
    uploaded = uploaded_digests(release)
    for name, digest in sums.items():
        if uploaded.get(name) != digest:
            # Only this exact commit's unpublished draft is eligible for repair.
            command('gh', 'release', 'upload', tag, str(directory / name), '--clobber')
    if uploaded_digests(get_release(tag)) != sums:
        raise ValueError('GitHub asset digests differ from verified local artifacts')
    # Pin the Git tag itself before publishing. The draft target is independently
    # checked above, including on a retry after a failed upload.
    if remote_tag(tag) is None:
        command('gh', 'api', '--method', 'POST', f'repos/{os.environ["GITHUB_REPOSITORY"]}/git/refs',
                '-f', f'ref=refs/tags/{tag}', '-f', f'sha={commit}')
    if remote_tag(tag) != commit:
        raise ValueError('Tag points to a different commit')
    command('gh', 'release', 'edit', tag, '--draft=false', '--latest=false')
    published = get_release(tag)
    if published['draft'] or not published['published_at'] or uploaded_digests(published) != sums:
        raise ValueError('Published release could not be verified')
    verify_public_downloads(published)


if __name__ == '__main__':
    if sys.argv[1:] == ['select']:
        select_release()
    elif len(sys.argv) == 3 and sys.argv[1] == 'publish':
        publish(Path(sys.argv[2]))
    else:
        sys.exit('Usage: subject_release.py select | publish ARTIFACT_DIRECTORY')
