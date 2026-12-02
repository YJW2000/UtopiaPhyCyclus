"""Exercise the original-crop reading attachment through both import protocols."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pymupdf
import pytest
from PIL import Image

from services.agent_skills.plugins.utopia_lab_tikz.assets.tools import clarify_crop
from services.ocr_image_service import materialize_ocr_crops, prepare_ocr_images
from services.papilot_question_project import prepare_question_project
from services.pdf_import_images import crop_pdf_region
from services.pdf_import_service import import_pdf
from utils.image_assets import copy_graphics, graphics_references, package_question_images, resolve_image
from utils.instrument_figures import find_reading_copy, list_figures, render_figures, set_figure_mode


CROP = r'\UtopiaImageCrop{1}{0,0,1000,1000}'


def marked(kind, crop):
    return f'[[INSTRUMENT:{kind}]]{crop}[[/INSTRUMENT]]'


def reading_files(source, root):
    figure, = list_figures(source)
    ref, = graphics_references(source)
    path = resolve_image(ref['path'], root)
    return figure, path, find_reading_copy(path, figure)


@pytest.mark.parametrize('kind', ['photo', 'unreproducible'])
def test_screenshot_original_remains_primary_and_copy_is_cached(tmp_path, kind):
    frame = Image.new('RGB', (64, 24), 'white')
    frame.paste('gray' if kind == 'photo' else 'silver', (1, 2, 15, 21))
    _, parts = prepare_ocr_images([frame], 'OCR')
    tag = kind + '-blurred'
    assert f'[[INSTRUMENT:{tag}]]' in parts[0]['text']
    raw = 'Before ' + marked(tag, CROP) + ' After'
    with patch.object(clarify_crop, 'enhance_crop', wraps=clarify_crop.enhance_crop) as enhance:
        for _ in range(2):
            source = materialize_ocr_crops(raw, [frame], tmp_path).latex
            figure, original, preview = reading_files(source, tmp_path)
            digest = sha256(original.read_bytes()).hexdigest()
            assert figure['kind'] == kind and figure['readingSha256'] == digest
            assert preview == original.with_name('instrument-reading-' + digest + '.png')
            assert render_figures(source, 'auto') == 'Before ' + figure['original'] + ' After'
            assert render_figures(source, 'tikz') == render_figures(source, 'auto')
            with Image.open(original) as crop, Image.open(preview) as copy:
                assert crop.tobytes() == frame.tobytes()
                assert copy.size == (128, 48)
        enhance.assert_called_once()
    with Image.open(preview) as cached:
        assert cached.tobytes() == clarify_crop.enhance_crop(frame).tobytes()
    assert list_figures(set_figure_mode(source, figure['id'], 'original'))[0]['readingSha256'] == digest
    assert list_figures(render_figures(source, 'auto', portable=True))[0]['readingSha256'] == digest
    Image.new('RGB', (64, 24), 'blue').save(original)
    assert find_reading_copy(original, figure) is None
    copy_graphics(source, tmp_path / 'archive', tmp_path)
    assert not list((tmp_path / 'archive').glob('instrument-reading-*.png'))


@pytest.mark.parametrize('image_input', [False, True], ids=['native-pdf', 'image-page'])
def test_pdf_cli_prompt_and_original_resolution_survive_moving_the_question(tmp_path, image_input):
    rect = [.25, .25, .75, .75]
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=240, height=160)
        if image_input:
            raster = Image.new('RGB', (480, 320), 'white')
            raster.paste('gray', (135, 84, 300, 220))
            stream = BytesIO()
            raster.save(stream, 'PNG')
            page.insert_image(page.rect, stream=stream.getvalue())
        else:
            page.insert_text((10, 20), 'Exam')
            page.draw_rect((65, 45, 155, 105), color=(.2, .2, .2))
        pdf_bytes = pdf.tobytes()
    reply = dict(status='ok', fragments=[
        dict(question_id='q1', number='1', kind='stem', latex='See this figure.'),
        dict(question_id='q1', number='', kind='solutions',
             latex='Before ' + marked('unreproducible-blurred', '[[FIG:meter]]') + ' After'),
    ], figures=[dict(id='meter', rect=rect)])
    with patch('services.pdf_import_service.run_local_codex_json', return_value=reply) as cli, \
            patch.object(clarify_crop, 'enhance_crop', wraps=clarify_crop.enhance_crop) as enhance:
        first = import_pdf(pdf_bytes, resource_dir=tmp_path, image_input=image_input)
        source = import_pdf(pdf_bytes, resource_dir=tmp_path, image_input=image_input)
        assert reading_files(first, tmp_path)[1].parent != reading_files(source, tmp_path)[1].parent
        enhance.assert_called_once()
    assert '[[INSTRUMENT:unreproducible-blurred]]' in cli.call_args.args[0]
    assert '[[INSTRUMENT:photo-blurred]]' in cli.call_args.args[0]
    figure, original, preview = reading_files(source, tmp_path)
    expected = crop_pdf_region(pdf_bytes, 1, rect)
    assert original.read_bytes() == expected
    assert source.index(r'\begin{solutions}') < source.index(figure['id'])
    assert 'Before ' + figure['original'] + ' After' in render_figures(source, 'auto')
    saved = package_question_images(source, '题目.tex', tmp_path / 'chapters', tmp_path)
    _, saved_original, saved_preview = reading_files(saved, tmp_path)
    assert saved_preview.parent == saved_original.parent == tmp_path / 'chapters' / '题目 相关图'
    destination = tmp_path / 'standalone'
    destination.mkdir()
    exported = copy_graphics(saved, destination / 'images', tmp_path, reference_base=destination)
    moved = tmp_path / 'moved'
    destination.rename(moved)
    _, moved_original, moved_preview = reading_files(exported, moved)
    assert moved_original.read_bytes() == expected and moved_preview.read_bytes() == preview.read_bytes()
    settings = dict(year='2026', paper_type='M', paper='样卷', number='1', subject='实验')
    project = prepare_question_project(tmp_path / 'managed', exported, '题目', moved, (moved,), settings)
    folder = Path(project['folder'])
    draft = (folder / 'question.tex').read_text(encoding='utf-8')
    _, isolated_original, isolated_preview = reading_files(draft, folder)
    assert isolated_original.read_bytes() == expected and isolated_preview.read_bytes() == preview.read_bytes()


def test_no_overwrite_repair_and_failure_preserve_crop(tmp_path):
    image = Image.new('RGB', (73, 31), 'silver')
    existing = materialize_ocr_crops(CROP, [image], tmp_path)
    original = tmp_path / existing.crops[0]['path']
    raw_bytes = original.read_bytes()
    digest = sha256(raw_bytes).hexdigest()
    primary = original.with_name(f'instrument-reading-{digest}.png')
    primary.write_bytes(b'manual version')
    original.with_suffix('.clear.png').write_bytes(b'another manual version')
    for old in ('photo', 'unreproducible'):
        source = materialize_ocr_crops(marked(old, CROP), [image], tmp_path).latex
        assert 'readingSha256' not in list_figures(source)[0]
    raw = marked('photo-blurred', CROP)
    with patch.object(clarify_crop, 'enhance_crop', side_effect=OSError('interrupted')):
        source = materialize_ocr_crops(raw, [image], tmp_path).latex
        figure, path, preview = reading_files(source, tmp_path)
        assert preview is None and path == original
        assert render_figures(source, 'auto') == figure['original']
        assert original.read_bytes() == raw_bytes
    copied = tmp_path / 'copied'
    copied.mkdir()
    (copied / primary.name).write_bytes(b'hand-edited in the new folder')
    exported = copy_graphics(source, copied, tmp_path)
    _, copied_original, copied_preview = reading_files(exported, tmp_path)
    assert copied_original.read_bytes() == raw_bytes
    assert copied_preview.name == f'instrument-reading-{digest}-2.png'
    assert (copied / primary.name).read_bytes() == b'hand-edited in the new folder'
    source = materialize_ocr_crops(raw, [image], tmp_path).latex
    _, _, preview = reading_files(source, tmp_path)
    assert preview.name == copied_preview.name
    preview.write_bytes(preview.read_bytes()[:50])
    source = materialize_ocr_crops(raw, [image], tmp_path).latex
    assert reading_files(source, tmp_path)[-1].name == f'instrument-reading-{digest}-3.png'
    assert primary.read_bytes() == b'manual version' and original.read_bytes() == raw_bytes
    assert original.with_suffix('.clear.png').read_bytes() == b'another manual version'


def test_simultaneous_requests_publish_one_complete_png(tmp_path):
    frame = Image.new('RGB', (109, 83), 'teal')
    original = materialize_ocr_crops(CROP, [frame], tmp_path).crops[0]['path']
    raw = marked('photo-blurred', CROP)
    with ThreadPoolExecutor(max_workers=4) as executor:
        jobs = [executor.submit(materialize_ocr_crops, raw, [frame], tmp_path) for _ in range(4)]
        paths = [reading_files(job.result().latex, tmp_path)[2] for job in jobs]
    directory = (tmp_path / original).parent
    assert list(directory.glob('instrument-reading-*.png')) == [paths[0]]
    assert len(set(paths)) == 1 and not list(directory.glob('.reading-*.tmp'))
    with Image.open(paths[0]) as view:
        assert view.tobytes() == clarify_crop.enhance_crop(frame).tobytes()
