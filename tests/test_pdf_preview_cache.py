import base64
import unittest
from unittest.mock import patch

from utils import pdf_selection


class PreviewCache(unittest.TestCase):
    def test_only_recent_small_pages_survive_in_each_session(self):
        def render(pdf, page, scale):
            return (b'x' * (9 * 1024 * 1024) if page == 99 else f'{pdf!r}/{page}'.encode(), 100)

        state = {}
        with patch.object(pdf_selection.st, 'session_state', state), patch.object(
                pdf_selection, 'render_pdf_page', side_effect=render) as rasterize:
            for page in (1, 2, 3, 3):
                encoded = pdf_selection._page_image(b'revision', page, 'document')
                self.assertEqual(base64.b64decode(encoded), render(b'revision', page, 2.0)[0])
            self.assertEqual(rasterize.call_count, 3)
            self.assertEqual(set(state['_pdf_selection_page_images']), {('document', 2), ('document', 3)})
            pdf_selection._page_image(b'revision', 99, 'document')
            self.assertNotIn(('document', 99), state['_pdf_selection_page_images'])
            with patch.object(pdf_selection.st, 'session_state', {}):
                pdf_selection._page_image(b'revision', 3, 'document')
            self.assertEqual(rasterize.call_count, 5)
