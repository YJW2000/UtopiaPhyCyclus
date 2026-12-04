"""Offline installation from a tiny test wheel, including two simultaneous first launches."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from tools.platform_launchers import launch


class SharedEnvironment(unittest.TestCase):
    def test_compatible_banks_share_one_install_and_keep_independent_state(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            wheel = root / 'utopia_test_pin-1.0-py3-none-any.whl'
            dist = 'utopia_test_pin-1.0.dist-info/'
            with zipfile.ZipFile(wheel, 'w') as z:
                z.writestr(dist + 'METADATA', 'Metadata-Version: 2.1\nName: utopia-test-pin\nVersion: 1.0\n')
                z.writestr(dist + 'WHEEL', 'Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
                z.writestr(dist + 'RECORD', ''.join(dist + file + ',,\n' for file in ('METADATA', 'WHEEL', 'RECORD')))
            banks = [root / subject for subject in ('physics', 'math', 'chemistry')]
            for bank in banks:
                bank.mkdir()
                (bank / 'chapters').mkdir()
                (bank / 'requirements.txt').write_text('Utopia_Test_Pin==1.0 # baseline\n', encoding='utf-8')
            (banks[1] / 'requirements.txt').write_text('utopia-test-pin==1.0\n', encoding='utf-8')
            env = dict(os.environ, UTOPIA_SHARED_ENV_DIR=str(root / 'cache'), PIP_NO_INDEX='1',
                       PIP_FIND_LINKS=str(root), PYTHONIOENCODING='utf-8')
            program = ('import sys; from pathlib import Path; from tools.platform_launchers.launch import prepare_runtime; '
                       'prepare_runtime(Path(sys.argv[1]))')

            def start(bank):
                result = subprocess.run([sys.executable, '-c', program, str(bank)], cwd=launch.ROOT, env=env,
                                        capture_output=True, encoding='utf-8', timeout=180)
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout

            with ThreadPoolExecutor(2) as pool:
                output = list(pool.map(start, banks[:2]))
            output.append(start(banks[2]))
            self.assertEqual(sum(line.count('正在安装题库依赖') for line in output), 1)
            interpreters = {json.loads((bank / '.runtime/platform-python.json').read_text())['python'] for bank in banks}
            self.assertEqual(len(interpreters), 1)
            self.assertTrue(Path(interpreters.pop()).is_file())
            self.assertFalse(any((bank / '.venv').exists() for bank in banks))
            self.assertFalse((root / 'cache/chapters').exists())
            # Losing the lock owner or failing a cold install cannot leave a permanent lock file blockade.
            lock = root / 'cache/crash.lock'
            crash = ('import os,sys; from pathlib import Path; from tools.platform_launchers.launch import install_lock; '
                     'ctx=install_lock(Path(sys.argv[1]));ctx.__enter__();os._exit(3)')
            self.assertEqual(subprocess.run([sys.executable, '-c', crash, str(lock)], cwd=launch.ROOT).returncode, 3)
            with launch.install_lock(lock):
                pass
            with patch.dict(os.environ, UTOPIA_SHARED_ENV_DIR=str(root / 'cache')):
                pins = launch.pinned_dependencies(banks[0])
                self.assertNotEqual(launch.environment_root(banks[0], pins),
                                    launch.environment_root(banks[0], {'utopia-test-pin': '2.0'}))
                (banks[0] / '.venv').mkdir()
                self.assertEqual(launch.environment_root(banks[0], pins), banks[0] / '.venv')
                (banks[0] / '.venv/pyvenv.cfg').write_text('home = missing', encoding='utf-8')
                self.assertNotEqual(launch.environment_root(banks[0], pins), banks[0] / '.venv')
