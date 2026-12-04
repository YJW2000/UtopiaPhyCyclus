import copy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from tools import subject_release as publisher


class SubjectReleaseTests(unittest.TestCase):
    def test_explicit_dispatch_uses_current_version_only_on_a_subject_branch(self):
        with TemporaryDirectory() as temp:
            event = Path(temp) / 'event.json'
            output = Path(temp) / 'output'
            with patch.dict(os.environ, GITHUB_REF_NAME='codex/math-bank', GITHUB_REF_TYPE='branch',
                            GITHUB_EVENT_NAME='workflow_dispatch', GITHUB_EVENT_PATH=str(event),
                            GITHUB_OUTPUT=str(output)), patch.object(publisher, 'command', return_value='1.2.1') as git:
                event.write_text('{"inputs":{"release_current":"false"}}')
                publisher.select_release()
                git.assert_not_called()
                self.assertFalse(output.exists())
                event.write_text('{"inputs":{"release_current":"true"}}')
                publisher.select_release()
                self.assertEqual(output.read_text().splitlines(), ['tag=math-v1.2.1', 'subject=math', 'version=1.2.1'])
                for key, value in [('GITHUB_REF_NAME', 'feature/preview'), ('GITHUB_REF_TYPE', 'tag')]:
                    with patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                        publisher.select_release()
                git.return_value = 'preview'
                with self.assertRaises(ValueError):
                    publisher.select_release()

    def test_only_increased_branch_version_selects_a_release(self):
        for branch, subject in publisher.BRANCHES.items():
            self.assertIsNone(publisher.release_tag(branch, '1.2.9', '1.2.9'))
            self.assertEqual(publisher.release_tag(branch, '1.2.9', '1.2.10'), f'{subject}-v1.2.10')
        for invalid in ('1.1.9', '1.2.09', '1.2.10-preview.1'):
            with self.assertRaises(ValueError):
                publisher.release_tag('main', '1.2.9', invalid)

    def test_require_subject_commit_and_platform_match_in_all_packages(self):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            commit = 'a' * 40
            (directory / 'THIRD_PARTY_NOTICES.txt').write_bytes(b'license')
            for subject, product in publisher.PRODUCTS.items():
                with self.subTest(subject=subject):
                    for platform in publisher.PLATFORMS:
                        path = directory / f'Utopia-{subject}-1.3.0-{platform}.zip'
                        manifest = {'subject': subject, 'platform': platform, 'version': '1.3.0', 'commit': commit}
                        with zipfile.ZipFile(path, 'w') as archive:
                            archive.writestr(f'{path.stem}/release-manifest.json', json.dumps(manifest))
                    installer = directory / f'{product}-Desktop-Preview-1.3.0-windows-x64.exe'
                    installer.write_bytes(b'exe')
                    sums = publisher.prepare_assets(directory, subject, '1.3.0', commit)
                    self.assertEqual(len(sums), 6)
                    self.assertEqual(sums[installer.name], publisher.file_digest(installer))
                    with self.assertRaisesRegex(ValueError, 'Incorrect build identity'):
                        publisher.prepare_assets(directory, subject, '1.3.0', 'b' * 40)

    def test_slow_build_only_yields_to_a_newer_published_subject_tag(self):
        tags = 'math-v9.0.0\nv1.2.0-desktop.99\nphysics-v1.2.9\nphysics-v1.2.11\n'
        with patch.dict(os.environ, GITHUB_REPOSITORY='owner/repo'), patch.object(publisher, 'command', return_value=tags):
            self.assertEqual(publisher.newer_release('physics', '1.2.10'), 'physics-v1.2.11')
            self.assertIsNone(publisher.newer_release('chemistry', '1.0.0'))
            self.assertIsNone(publisher.newer_release('physics', '1.3.0'))

    def test_resume_partial_draft_and_retry_published_release(self):
        sha = 'a' * 40
        tag = 'physics-v1.3.0'
        sums = {'installer.exe': 'sha256:one', 'ipad.zip': 'sha256:two'}
        draft = {'draft': True, 'tag_name': tag, 'target_commitish': sha, 'assets': [
            {'name': 'installer.exe', 'digest': 'sha256:one', 'state': 'uploaded'}]}
        calls = []
        pinned = []

        def execute(*args):
            calls.append(args)
            if args[:2] == ('git', 'rev-parse'):
                return sha
            if args[:3] == ('gh', 'release', 'upload'):
                name = Path(args[4]).name
                draft['assets'].append({'name': name, 'digest': sums[name], 'state': 'uploaded'})
            elif args[:3] == ('gh', 'api', '--method'):
                pinned.append(sha)
            elif args[:3] == ('gh', 'release', 'edit'):
                self.assertEqual(pinned, [sha])
                self.assertEqual(publisher.uploaded_digests(draft), sums)
                draft.update(draft=False, published_at='2026-12-04T00:00:00Z')

        with patch.dict(os.environ, SUBJECT='physics', VERSION='1.3.0', GITHUB_SHA=sha,
                        GITHUB_REF_NAME='main', GITHUB_REPOSITORY='owner/repo'), \
             patch.object(publisher, 'command', side_effect=execute), \
             patch.object(publisher, 'remote_tag', side_effect=lambda _: next(iter(pinned), None)), \
             patch.object(publisher, 'newer_release', return_value=None), \
             patch.object(publisher, 'prepare_assets', return_value=sums), \
             patch.object(publisher, 'get_release', side_effect=lambda _: copy.deepcopy(draft)), \
             patch.object(publisher, 'verify_public_downloads') as verify_downloads, \
             patch.object(publisher, 'verify_published') as verify:
            publisher.publish(Path('out'))
            self.assertFalse(draft['draft'])
            self.assertEqual([Path(c[4]).name for c in calls if c[:3] == ('gh', 'release', 'upload')], ['ipad.zip'])
            calls.clear()
            publisher.publish(Path('out'))
            self.assertEqual(calls, [('git', 'rev-parse', 'HEAD')])
            verify.assert_called_once()
            self.assertEqual(verify_downloads.call_count, 2)
            pinned[0] = 'b' * 40
            with self.assertRaisesRegex(ValueError, 'another commit'):
                publisher.publish(Path('out'))
