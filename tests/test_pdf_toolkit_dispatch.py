import io
import json
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from services import pdf_import_service
from services.ocr_toolkit import dispatch_hint


@pytest.fixture
def instrument():
    plugin = Path(pdf_import_service.__file__).parent / 'agent_skills' / 'plugins' / 'utopia_lab_tikz'
    subject = json.loads((plugin / 'manifest.json').read_text(encoding='utf-8'))['ocr_subject']
    return {
        'physics': ('电流表', 'ammeter', '物理'),
        'math': ('刻度尺', 'ruler', '数学'),
        'chemistry': ('容量瓶', 'volumetric-flask', '化学'),
    }[subject]


def scan(native_text=''):
    raster = Image.new('RGB', (320, 180), 'white')
    raster.paste((40, 80, 120), (155, 85, 165, 95))
    png = io.BytesIO()
    raster.save(png, format='PNG')
    with pymupdf.open() as document:
        page = document.new_page(width=320, height=180)
        page.insert_image(page.rect, stream=png.getvalue())
        if native_text:
            page.insert_text((25, 45), native_text, fontname='china-s')
        return document.tobytes()


def result(body):
    fragment = dict(question_id='q1', number='1', kind='stem', latex=body)
    if 'subjects' in pdf_import_service._PAGE_SCHEMA['properties']['fragments']['items']['required']:
        fragment['subjects'] = []
    return dict(status='ok', fragments=[fragment], figures=[])


@pytest.mark.parametrize('image_input', [False, True], ids=['pdf-scan', 'desktop-screenshot'])
@pytest.mark.parametrize('lookup', [False, True], ids=['ordinary', 'instrument'])
def test_image_routing_uses_original_page_and_preserves_cli_contract(
        tmp_path, monkeypatch, instrument, image_input, lookup):
    query, shape, subject = instrument
    expected = r'\begin{tikzpicture}\pic {lab/' + shape + r'};\end{tikzpicture}' if lookup else '求三角形的面积。'
    custom = '按原题保留小问次序'
    (tmp_path / 'ocr_prompt.txt').write_text(custom, encoding='utf-8')
    calls = []

    def cli(prompt, schema, images, **options):
        assert custom in prompt and prompt.count(dispatch_hint()) == 1
        assert schema is pdf_import_service._PAGE_SCHEMA
        assert len(images) == 1 and images[0].startswith(b'\x89PNG\r\n\x1a\n')
        assert options == ({'timeout': 73} if image_input else {})
        if not calls:
            assert '【本题仪器资料' not in prompt
            with Image.open(io.BytesIO(images[0])) as submitted:
                w, h = submitted.size
                assert submitted.getpixel((w // 2, h // 2)) == (40, 80, 120)
                if image_input:
                    assert (w, h) == (320, 180)
        else:
            assert images[0] == calls[0]
            assert f'【本题仪器资料·{subject}】' in prompt and f'lab/{shape}' in prompt
        calls.append(images[0])
        return result(f'[[LAB_LOOKUP:{query}]]' if lookup and len(calls) == 1 else expected)

    monkeypatch.setattr(pdf_import_service, 'run_local_codex_json', cli)
    stages, progress = [], []
    source = pdf_import_service.import_pdf(
        scan(), resource_dir=tmp_path, prompt_library=tmp_path, image_input=image_input, image_timeout=73,
        on_stage=stages.append, on_progress=lambda page, total: progress.append((page, total)))
    assert expected in source and '[[LAB_LOOKUP:' not in source
    assert len(calls) == (2 if lookup else 1)
    assert progress == [(1, 1)]
    assert stages == (['正在等待模型转录图片', '正在整理 LaTeX 和插图'] if image_input else [])


def test_searchable_pdf_routes_by_native_text_on_first_call(tmp_path, monkeypatch, instrument):
    query, shape, subject = instrument
    prompts = []

    def cli(prompt, schema, images):
        prompts.append(prompt)
        assert f'{subject}题识别只调用{subject}题库仪器资料' in prompt
        assert prompt.count(dispatch_hint()) == 1 and f'【本题仪器资料·{subject}】' in prompt
        assert f'lab/{shape}' in prompt and query in prompt
        assert schema is pdf_import_service._PAGE_SCHEMA and images[0].startswith(b'\x89PNG')
        return result('按题图读数。')

    monkeypatch.setattr(pdf_import_service, 'run_local_codex_json', cli)
    source = pdf_import_service.import_pdf(scan('读出图中' + query + '的示数'), resource_dir=tmp_path)
    assert len(prompts) == 1 and '按题图读数。' in source
