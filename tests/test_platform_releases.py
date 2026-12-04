"""Exercise reproducible Git-based archives and their independent verification."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from tools import build_platform_releases as builder


class PlatformReleases(unittest.TestCase):
    def test_redirected_launcher_supports_western_windows_code_page(self):
        launcher = builder.ROOT / builder.LAUNCHERS / 'launch.py'
        env = dict(os.environ, PYTHONIOENCODING='cp1252:strict')
        result = subprocess.run([sys.executable, str(launcher), '--help'], env=env, capture_output=True, check=True)
        self.assertIn('启动', result.stdout.decode('utf-8'))

    def test_build_from_commit_then_detect_archive_tampering(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            skill = 'services/agent_skills/plugins/math-image-to-latex/SKILL.md'
            required = ['VERSION', skill, 'LICENSE', 'NOTICE.md']
            inputs = {skill: 'math', 'VERSION': '1.2.3', builder.GUIDE: 'guide',
                      'LICENSE': 'license', 'NOTICE.md': 'notice',
                      'utils/core_config.py': 'from utils.subject_catalog import SUBJECTS',
                      'utils/subject_catalog.py': 'SUBJECTS = ["集合", "函数", "未分类"]',
                      'services/example.py': 'committed\n', 'chapters/private.tex': 'private bank'}
            inputs.update(dict.fromkeys(builder.IOS_FILES, 'native project\n'))
            inputs[builder.PLAYGROUND_MANIFEST] = 'org.utopiacyclus.bank.physics 乌托邦高中物理题库助手 displayVersion: "1.0.0"'
            for name in (builder.WINDOWS, builder.MACOS, 'launch.py', 'bootstrap-windows.ps1'):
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
                 patch.object(builder.release, 'FILES', required), \
                 patch.object(builder.release, 'TREES', {'services': {'.py'}, 'utils': {'.py'}}):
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
                        self.assertEqual(names & {'services/untracked.py', 'chapters/private.tex'}, set())
                        self.assertEqual(builder.WINDOWS in names, 'windows' in archive.stem)
                        self.assertEqual(builder.MACOS in names, 'macos' in archive.stem)
                        self.assertEqual(builder.LAUNCHERS + 'bootstrap-windows.ps1' in names, archive.stem.endswith('-windows'))
                        self.assertNotIn('iPad.html', names)
                        if archive.stem.endswith('-ipad'):
                            self.assertFalse(any(name.endswith('.py') for name in names))
                            self.assertFalse(any(name.startswith('ios/') for name in names))
                            manifest = z.read(f'{archive.stem}/Utopia-math.swiftpm/Package.swift').decode()
                            self.assertIn('org.utopiacyclus.bank.math', manifest)
                            self.assertIn('乌托邦高中数学题库助手', manifest)
                            self.assertIn('displayVersion: "1.2.3"', manifest)
                            self.assertNotIn('.package(', manifest)
                            for item in builder.IOS_FILES:
                                member = f'{archive.stem}/Utopia-math.swiftpm/{item.removeprefix("ios/")}'
                                self.assertEqual(z.read(member), inputs[item].encode())
                            config = json.loads(z.read(f'{archive.stem}/Utopia-math.swiftpm/App/BankConfig.json'))
                            self.assertEqual(config, {'subject': 'math', 'displayName': '乌托邦高中数学题库助手',
                                                      'version': '1.2.3', 'chapters': ['集合', '函数', '未分类']})
                        else:
                            self.assertEqual(z.read(f'{archive.stem}/services/example.py'), b'committed\n')
                            self.assertFalse(names & builder.IOS_FILES)
                with zipfile.ZipFile(artifacts[0], 'a') as z:
                    z.writestr('unexpected.txt', b'injected')
                with self.assertRaisesRegex(ValueError, 'Unexpected'):
                    builder.run(output, verify=True)
