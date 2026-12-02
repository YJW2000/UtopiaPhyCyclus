import shutil
import subprocess
import time
from unittest.mock import patch

import pymupdf
import pytest
from PIL import Image

from services.instrument_comparison import _measure, _raster, compare_figure, verify_figure
from services.desktop_workspace import DesktopWorkspace
from services.ocr_image_service import OcrCropError, materialize_ocr_crops
from services.pdf_import_service import import_pdf
from utils.image_assets import copy_graphics, package_question_images, resolve_image, graphics_references
from utils.instrument_figures import get_project_mode, list_figures, render_figures, set_figure_kind, set_figure_mode, set_project_mode


CROP = r'\UtopiaImageCrop[0.8]{1}{0,0,1000,1000}'
DRAW = r'\begin{tikzpicture}\path[use as bounding box] (0,0) rectangle (2,1);\fill (.4,.3) rectangle (1.6,.7);\end{tikzpicture}'


def paired(crop, drawing=DRAW):
    return '[[INSTRUMENT]]' + crop + drawing + '[[/INSTRUMENT]]'


def test_web_import_preserves_location_and_moves_both_assets(tmp_path):
    image = Image.new('RGB', (140, 70), 'green')
    result = materialize_ocr_crops(r'\choice{A' + paired(CROP) + '}XYZ', [image], tmp_path)
    entry, = list_figures(result.latex)
    assert entry['tikz'] == DRAW and entry['status'] == 'unverified'
    assert render_figures(result.latex, 'auto') == r'\choice{A' + entry['original'] + '}XYZ'
    location = tmp_path / 'chapters' / 'module' / '2026'
    source = package_question_images(result.latex, 'q.tex', location, tmp_path)
    outside = tmp_path / 'isolated'
    exported = copy_graphics(source, outside / 'pictures', tmp_path, location, reference_base=outside)
    ref = graphics_references(exported)[0]
    assert resolve_image(ref['path'], outside).parent == outside / 'pictures'
    vector, = (outside / 'pictures').glob('instrument-*.tex')
    assert vector.read_text(encoding='utf-8').strip() == DRAW
    assert list_figures(exported)[0]['id'] == entry['id']


def test_invalid_candidate_never_shadows_original(tmp_path):
    image = Image.new('RGB', (120, 40))
    source = materialize_ocr_crops(paired(CROP, DRAW.replace(r'\fill', r'\input{notes}\fill')), [image], tmp_path).latex
    assert list_figures(source)[0]['tikz'] == ''
    with pytest.raises(OcrCropError):
        materialize_ocr_crops(paired(CROP) + ' %<utopia-instrument fake', [image], tmp_path)
    with pytest.raises(OcrCropError):
        materialize_ocr_crops(paired(CROP + CROP), [image], tmp_path)


def test_pdf_import_pairs_figures_in_answers_and_solution_in_place(tmp_path):
    with pymupdf.open() as doc:
        pg = doc.new_page(width=100, height=80)
        pg.draw_rect((20, 20, 50, 50))
        data = doc.tobytes()
    result = {'status': 'ok', 'fragments': [
        dict(question_id='q1', number='1', kind='stem', latex='What is the reading?'),
        dict(question_id='q1', number='', kind='solutions', latex='see ' + paired('[[FIG:meter]]') + ' here'),
    ], 'figures': [dict(id='meter', rect=[.1, .1, .9, .8])]}
    with patch('services.pdf_import_service.run_local_codex_json', return_value=result):
        source = import_pdf(data, resource_dir=tmp_path)
    entry, = list_figures(source)
    assert entry['tikz'] == DRAW and source.index(r'\begin{solutions}') < source.index(entry['id'])
    assert resolve_image(graphics_references(source)[0]['path'], tmp_path).is_file()
    result['fragments'][1]['latex'] = paired('[[FIG:meter]]', r'\begin{tikzpicture}\input{unknown}')
    with patch('services.pdf_import_service.run_local_codex_json', return_value=result):
        source = import_pdf(data, resource_dir=tmp_path)
    assert list_figures(source)[0]['tikz'] == '' and len(graphics_references(source)) == 1


@pytest.mark.skipif(not shutil.which('xelatex'), reason='需要真正的 XeLaTeX 栅格输出')
def test_verification_is_measured_and_drawing_edits_revoke_it(tmp_path):
    original, aligned = _raster(DRAW, (240, 120))
    assert aligned
    source = materialize_ocr_crops(paired(CROP), [original], tmp_path, padding_ratio=0).latex
    entry, = list_figures(source)
    roi = [[35, 22, 75, 95], [155, 24, 210, 95]]
    report = compare_figure(source, entry['id'], tmp_path, roi=roi)
    assert report['passed'] and report['contourWithinOne'] and report['pixelFraction'] == 1
    assert report['overlayPreview'].startswith('data:image/png;base64,')
    with pytest.raises(ValueError):
        verify_figure(source, entry['id'], tmp_path, roi=roi)
    with pytest.raises(ValueError):
        verify_figure(source, entry['id'], tmp_path, semantics_confirmed=True)
    clean = verify_figure(source, entry['id'], tmp_path, roi=roi, semantics_confirmed=True)
    assert list_figures(clean)[0]['status'] == 'verified'
    assert get_project_mode(tmp_path) == 'auto'
    set_project_mode(tmp_path, 'tikz')
    assert render_figures(clean, get_project_mode(tmp_path)) == DRAW
    portable = render_figures(clean, 'tikz', portable=True)
    assert portable.startswith(r'\iffalse') and r'\resizebox{0.80\linewidth}' in portable
    exported = copy_graphics(portable, tmp_path / 'bundle' / 'images', tmp_path)
    assert len(list((tmp_path / 'bundle' / 'images').glob('instrument-review-*.json'))) == 1
    assert render_figures(exported, 'tikz', project_dir=tmp_path / 'bundle') == DRAW
    exported_path = resolve_image(graphics_references(exported)[0]['path'], tmp_path / 'bundle')
    Image.new('RGB', original.size, 'red').save(exported_path)
    assert list_figures(exported, project_dir=tmp_path / 'bundle')[0]['status'] == 'unverified'
    assert render_figures(exported, 'auto', project_dir=tmp_path / 'bundle') == list_figures(exported)[0]['original']
    assert render_figures(set_figure_mode(clean, entry['id'], 'original'), 'tikz') == entry['original']
    changed = clean.replace('(1.6,.7)', '(.7,.7)')
    assert list_figures(changed)[0]['status'] == 'unverified'
    assert render_figures(changed, 'auto') == entry['original']
    with pytest.raises(ValueError):
        verify_figure(changed, entry['id'], tmp_path, roi=roi, semantics_confirmed=True)


@pytest.mark.skipif(not shutil.which('xelatex'), reason='自动图版需要实际验证候选能编译')
def test_auto_draws_reproducible_lines_and_keeps_photos_or_missing_details(tmp_path):
    original, _ = _raster(DRAW, (240, 120))
    def converted(kind, image, vector=DRAW):
        raw = paired(CROP, vector).replace('[[INSTRUMENT]]', f'[[INSTRUMENT:{kind}]]')
        return materialize_ocr_crops(raw, [image], tmp_path, padding_ratio=0).latex
    exact = converted('diagram', original)
    verified, = list_figures(exact, project_dir=tmp_path)
    assert verified['status'] == 'verified' and render_figures(exact, 'auto', project_dir=tmp_path) == DRAW
    different = original.copy()
    different.paste('red', (10, 8, 14, 16))
    line = converted('diagram', different)
    figure, = list_figures(line)
    assert figure['status'] == 'unverified' and render_figures(line, 'auto') == DRAW
    assert render_figures(set_figure_kind(line, figure['id'], 'unreproducible'), 'auto') == figure['original']
    assert render_figures(set_figure_mode(line, figure['id'], 'original'), 'auto') == figure['original']
    photo = converted('photo', different)
    assert render_figures(photo, 'auto') == list_figures(photo)[0]['original']
    assert render_figures(photo, 'tikz') == DRAW
    pending = converted('diagram', different, '')
    assert list_figures(pending)[0]['kind'] == 'unreproducible'
    broken = converted('diagram', different, DRAW.replace(r'\fill', r'\fill[nonexistent-key]'))
    assert render_figures(broken, 'auto') == list_figures(broken)[0]['original']


def test_background_and_missing_critical_features_do_not_pass():
    reference = Image.new('RGB', (120, 80), 'white')
    reference.paste('black', (22, 10, 24, 57))
    actual = Image.new('RGB', reference.size, 'white')
    actual.paste('black', (28, 10, 30, 57))
    overall, roi = _measure(reference, actual, [(18, 4, 38, 63)])
    assert overall['fraction'] < .95
    assert roi['displacedEdgePixels'] and not roi['passed']


@pytest.mark.skipif(not shutil.which('xelatex'), reason='需要真正的 XeLaTeX 离线导出')
def test_desktop_mode_invalidation_and_moved_native_tex_export(tmp_path):
    bank = tmp_path / 'library'
    (bank / 'chapters').mkdir(parents=True)
    workspace = DesktopWorkspace(bank, tmp_path / 'state')
    try:
        image = Image.new('RGB', (240, 120), 'white')
        image.paste('black', (40, 30, 160, 70))
        source = materialize_ocr_crops(paired(CROP), [image], bank, padding_ratio=0).latex
        full = r'\documentclass{article}\usepackage{tikz}\begin{document}' + '\n' + source + '\n' + r'\end{document}'
        draft = workspace.create({'source': full})
        request = {'id': draft['id'], 'revision': draft['revision']}
        job = workspace.compile(request)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            task = workspace.jobs.get({'id': job['taskId']})
            if task['status'] not in ('running', 'queued'):
                break
            time.sleep(.1)
        assert task['status'] == 'succeeded', task.get('error')
        assert workspace.open(request)['previewCurrent']
        set_project_mode(bank, 'tikz')
        assert not workspace.open(request)['previewCurrent']
        bundle = tmp_path / 'export'
        bundle.mkdir()
        workspace.export_tex(dict(request, path=str(bundle / 'paper.tex')))
        moved = tmp_path / 'renamed'
        shutil.copytree(bundle, moved)
        offline = subprocess.run(['xelatex', '-no-shell-escape', '-halt-on-error', '-interaction=batchmode', 'paper.tex'],
                                 cwd=moved, timeout=60, capture_output=True)
        assert offline.returncode == 0, (moved / 'paper.log').read_text(errors='replace')[-1500:]
        with pymupdf.open(moved / 'paper.pdf') as pdf:
            assert len(pdf) == 1 and pdf[0].get_drawings() and not pdf[0].get_images()
        assert len(list((moved / 'paper 相关图').glob('instrument-*.tex'))) == 1
    finally:
        workspace.jobs.close()
