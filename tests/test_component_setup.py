from contextlib import redirect_stdout
from io import StringIO
import sys
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from services import component_setup


class ComponentSetupTests(unittest.TestCase):
    def test_setup_retries_and_preserves_personal_config(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            example = b'# example\n'
            (root / 'env.example').write_bytes(example)
            messages = StringIO()
            with redirect_stdout(messages), patch.dict(sys.modules, dotenv=SimpleNamespace(load_dotenv=lambda path: None)), \
                 patch.object(component_setup, 'check_pdf') as pdf, \
                 patch.object(component_setup, 'check_codex', side_effect=[RuntimeError('login pending'), None]) as codex:
                self.assertEqual(component_setup.configure_components(root), 1)
                self.assertEqual((root / '.env').read_bytes(), example)
                (root / '.env').write_bytes(b'personal\n')
                self.assertEqual(component_setup.configure_components(root), 0)
                self.assertEqual((root / '.env').read_bytes(), b'personal\n')
                self.assertIn('[待配置] Codex 登录', messages.getvalue())
                self.assertIn('[通过] Codex 登录', messages.getvalue())
                self.assertEqual(pdf.call_count, 2)
                self.assertEqual(codex.call_count, 2)
