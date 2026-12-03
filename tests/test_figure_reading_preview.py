from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image

from services.instrument_comparison import reading_image, reading_png
from services.instrument_figure_ui import desktop_handlers
from utils.instrument_figures import _block, editor_figures, list_figures


def test_ordinary_and_paired_photos_use_original_pixels(tmp_path):
    folder = tmp_path / 'assets'
    folder.mkdir()
    original = folder / 'sample.png'
    image = Image.new('RGBA', (27, 11), (32, 48, 64, 197))
    image.save(original)
    before = original.read_bytes()
    plain = r'\includegraphics{sample.png}'
    paired = _block('a' * 32, 'inherit', 'unverified', plain, '', kind='photo')
    source = r'\graphicspath{{assets/}}' + '\n' + plain + '\n' + paired
    standalone, pair = editor_figures(source)
    assert standalone['previewOnly'] and pair['id'] == 'a' * 32
    assert len(list_figures(source)) == 1
    for item in (standalone, pair):
        raw, path = reading_image(source, item['id'], tmp_path)
        assert path == original and raw.tobytes() == image.tobytes()
        enhanced, _ = reading_image(source, item['id'], tmp_path, enhanced=True)
        png = Image.open(BytesIO(reading_png(enhanced)))
        assert png.size == (54, 22) and png.getpixel((0, 0))[3] == 197
    assert original.read_bytes() == before


def test_desktop_reading_export_and_path_fence(tmp_path):
    root = tmp_path / 'library'
    root.mkdir()
    src = root / 'photo.png'
    Image.new('RGB', (20, 12), 'white').save(src)
    before = src.read_bytes()
    source = r'\includegraphics{photo.png}'
    figure, = editor_figures(source)
    def run(fn, _id):
        job = SimpleNamespace(publish=lambda make: setattr(job, 'result', make()))
        fn(job)
        return job.result
    ws = SimpleNamespace(_read=lambda _: {'id': 'd'}, _directory=lambda _: root,
                         jobs=SimpleNamespace(submit=run))
    handlers = desktop_handlers(root, ws)
    params = dict(id='d', source=source, figure=figure['id'])
    assert handlers['figures.preview'](params)['width'] == 20
    assert handlers['figures.preview']({**params, 'enhanced': True})['width'] == 40
    with pytest.raises(ValueError):
        handlers['figures.export_png']({**params, 'path': str(src)})
    target = tmp_path / 'export.png'
    handlers['figures.export_png']({**params, 'path': str(target)})
    assert Image.open(target).size == (40, 24) and src.read_bytes() == before
    escaped = r'\includegraphics{../export.png}'
    with pytest.raises(ValueError):
        reading_image(escaped, editor_figures(escaped)[0]['id'], root)


def test_imported_relative_asset_and_legacy_source_cannot_be_overwritten(tmp_path):
    from time import monotonic, sleep

    from services.desktop_workspace import DesktopWorkspace

    bank = tmp_path / 'library'
    (bank / 'chapters').mkdir(parents=True)
    external = tmp_path / '外部录题'
    related = external / '试卷 相关图'
    related.mkdir(parents=True)
    source_png = related / '甲 图.png'
    Image.new('RGB', (37, 19), 'red').save(source_png)
    original = source_png.read_bytes()
    tex = external / '试卷.tex'
    tex.write_text(r'\includegraphics{试卷 相关图/甲 图.png}', encoding='utf8')
    ws = DesktopWorkspace(bank, tmp_path / 'state')

    def result(task):
        deadline = monotonic() + 10
        while monotonic() < deadline:
            state = ws.jobs.get({'id': task['taskId']})
            if state['status'] not in ('queued', 'running'):
                return state
            sleep(.025)
        pytest.fail('题图任务未结束')

    try:
        doc = ws.create({'path': str(tex)})
        handlers = desktop_handlers(bank, ws)
        request = {'id': doc['id'], 'source': doc['source']}
        item, = handlers['figures.list'](request)
        request['figure'] = item['id']
        assert 'images/' in doc['source']
        assert result(handlers['figures.preview']({**request, 'enhanced': True}))['result']['width'] == 74
        def protect():
            job = result(handlers['figures.export_png']({**request, 'path': str(source_png)}))
            assert job['status'] == 'failed' and '来源原图' in job['error']
            assert source_png.read_bytes() == original
        protect()
        legacy = ws._read(doc['id'])
        legacy.pop('_sourceImagePaths')
        ws._write(legacy)
        protect()
        output = related / '甲 图-清晰化.png'
        saved = result(handlers['figures.export_png']({**request, 'path': str(output)}))
        assert saved['status'] == 'succeeded'
        with Image.open(output) as enhanced:
            assert enhanced.size == (74, 38)
        assert source_png.read_bytes() == original
    finally:
        ws.jobs.close()


def test_reading_preview_reuses_verified_cache_and_recovers_from_damage(tmp_path, monkeypatch):
    from hashlib import sha256
    from utils.instrument_figures import _ensure_reading_copy
    from services.agent_skills.plugins.utopia_lab_tikz.assets.tools import clarify_crop

    path = tmp_path / 'slide.png'
    Image.new('RGB', (21, 13), (98, 122, 117)).save(path)
    payload = path.read_bytes()
    digest = sha256(payload).hexdigest()
    cached = _ensure_reading_copy(path, digest, payload)
    assert cached is not None
    source = _block('e' * 32, 'inherit', 'unverified', r'\includegraphics{slide.png}', '',
                    kind='photo', reading=digest)
    entry, = editor_figures(source)
    assert entry['readingSha256'] == digest
    original_enhance = clarify_crop.enhance_crop
    with monkeypatch.context() as patch:
        patch.setattr(clarify_crop, 'enhance_crop', lambda *_a, **_kw: pytest.fail('未使用有效阅读副本'))
        preview, _ = reading_image(source, entry['id'], tmp_path, enhanced=True)
        assert preview.size == (42, 26)
        assert reading_image(source, entry['id'], tmp_path)[0].size == (21, 13)
    cached.write_bytes(b'not a PNG')
    regenerated, _ = reading_image(source, entry['id'], tmp_path, enhanced=True)
    with Image.open(path) as raw:
        assert regenerated.tobytes() == original_enhance(raw, kind='photo').tobytes()
    assert path.read_bytes() == payload
