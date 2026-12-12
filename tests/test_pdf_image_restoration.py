import base64
from io import BytesIO
import json

from PIL import Image

from services import pdf_import_workflow as workflow


def _png(width, height):
    output = BytesIO()
    Image.new('RGB', (width, height), '#e2e1df').save(output, format='PNG')
    return output.getvalue()


def test_high_resolution_edit_uses_the_configured_gateway(monkeypatch):
    original = _png(120, 90)
    candidate = _png(2048, 1536)
    monkeypatch.delenv('UTOPIA_DESKTOP_LIBRARY', raising=False)
    monkeypatch.setenv('AI_BASE_URL', 'http://127.0.0.1:9090/gateway/v1/chat/completions')
    monkeypatch.setenv('AI_API_KEY', 'test-key')
    monkeypatch.setenv('AI_IMAGE_EDIT_MODEL', 'gemini-3-pro-image')

    class Response:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def iter_content(self, _):
            data = base64.b64encode(candidate).decode('ascii')
            yield json.dumps({'candidates': [{'content': {'parts': [
                {'inlineData': {'data': data}},
            ]}}]}).encode('utf-8')

    def post(url, *, headers, json, **options):
        assert url == 'http://127.0.0.1:9090/gateway/v1beta/models/gemini-3-pro-image:generateContent'
        assert headers == {'Authorization': 'Bearer test-key'}
        assert options['allow_redirects'] is False
        assert json['generationConfig']['imageConfig'] == {'imageSize': '2K', 'aspectRatio': '4:3'}
        attachment = json['contents'][0]['parts'][1]['inlineData']
        assert base64.b64decode(attachment['data']) == original
        return Response()

    monkeypatch.setattr(workflow.requests, 'post', post)
    monkeypatch.setattr(workflow, '_same_content', lambda original, edited: True)
    assert Image.open(BytesIO(workflow.restore_crop(original))).size == (2048, 1536)
    monkeypatch.setattr(workflow, '_same_content', lambda original, edited: False)
    assert workflow.restore_crop(original) is None
    Response.status_code = 503
    assert workflow.restore_crop(original) is None
