"""Exercise reproducible Git-based archives and their independent verification."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from tools import build_platform_releases as builder


class PlatformReleases(unittest.TestCase):
    def test_build_from_commit_then_detect_archive_tampering(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            skill = 'services/agent_skills/plugins/math-image-to-latex/SKILL.md'
            required = ['VERSION', skill]
            inputs = {skill: 'math', 'VERSION': '1.2.3', builder.GUIDE: 'guide',
                      'services/example.py': 'committed\n', 'chapters/private.tex': 'private bank'}
            for name in (builder.WINDOWS, builder.MACOS, 'iPad.html', 'launch.py'):
                inputs[builder.LAUNCHERS + name] = 'launcher\n'
            for name, contents in inputs.items():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(contents.encode())
            subprocess.run(['git', 'init', '-q'], cwd=root, check=True)
            subprocess.run(['git', 'add', '.'], cwd=root, check=True)
            subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                            '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture'], cwd=root, check=True)
            (root / 'services/example.py').write_text('local edit', encoding='utf-8')
            (root / 'services/untracked.py').write_text('local draft', encoding='utf-8')
            output = root / 'out'
            with patch.object(builder, 'ROOT', root), patch.object(builder.release, 'ROOT', root), \
                 patch.object(builder.release, 'FILES', required), patch.object(builder.release, 'TREES', {'services': {'.py'}}):
                builder.run(output)
                original = (output / 'SHA256SUMS.txt').read_bytes()
                builder.run(output)
                self.assertEqual((output / 'SHA256SUMS.txt').read_bytes(), original)
                builder.run(output, verify=True)
                artifacts = sorted(output.glob('*.zip'))
                self.assertEqual(len(artifacts), 3)
                for archive in artifacts:
                    with zipfile.ZipFile(archive) as z:
                        names = {name.split('/', 1)[1] for name in z.namelist()}
                        self.assertEqual(z.read(f'{archive.stem}/services/example.py'), b'committed\n')
                        self.assertEqual(names & {'services/untracked.py', 'chapters/private.tex'}, set())
                        self.assertEqual(builder.WINDOWS in names, 'windows' in archive.stem or 'ipad' in archive.stem)
                        self.assertEqual(builder.MACOS in names, 'macos' in archive.stem or 'ipad' in archive.stem)
                with zipfile.ZipFile(artifacts[0], 'a') as z:
                    z.writestr('unexpected.txt', b'injected')
                with self.assertRaisesRegex(ValueError, 'Unexpected'):
                    builder.run(output, verify=True)
