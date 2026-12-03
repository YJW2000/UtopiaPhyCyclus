"""Render and compare the actual candidate in the question on its original pixel grid."""
from __future__ import annotations

import base64
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageChops, ImageCms, ImageOps

from services.file_service import atomic_write_bytes
from services.tex_compile_service import compile_tex_preview
from utils.image_assets import graphics_references, resolve_image
from utils.instrument_figures import _embed, _update, _valid_candidate, candidate_digest, list_figures
from utils.tikz_ops import _build_standalone_document


def _thumbnail(image):
    small = image.copy()
    small.thumbnail((680, 440), Image.Resampling.LANCZOS)
    stream = BytesIO()
    small.save(stream, 'PNG')
    return 'data:image/png;base64,' + base64.b64encode(stream.getvalue()).decode('ascii')


def _original_path(figure, project_dir, source_dir, source=""):
    refs = graphics_references(figure['original'])
    root, local = Path(project_dir).resolve(), Path(source_dir or project_dir).resolve()
    if len(refs) != 1 or refs[0]['code'] != figure['original']:
        raise ValueError('原图引用无效。')
    path = resolve_image(refs[0]['path'], root, local, source)
    if not any(path.is_relative_to(allowed) for allowed in (root, local)):
        raise ValueError('原图须保存在题库或当前工作稿资源目录。')
    return path


def _original(figure, project_dir, source_dir):
    path = _original_path(figure, project_dir, source_dir)
    payload = path.read_bytes()
    with Image.open(BytesIO(payload)) as raw:
        if raw.width * raw.height > 48_000_000:
            raise ValueError('原图超过 4800 万像素。')
        frame = ImageOps.exif_transpose(raw)
        rgba = frame.convert('RGBA')
        if frame.info.get('icc_profile'):
            converted = ImageCms.profileToProfile(frame.convert('RGB'), ImageCms.ImageCmsProfile(
                BytesIO(frame.info['icc_profile'])), ImageCms.createProfile('sRGB'), outputMode='RGB')
            converted.putalpha(rgba.getchannel('A'))
            rgba = converted
        canvas = Image.new('RGB', frame.size, 'white')
        canvas.paste(rgba, mask=rgba.getchannel('A'))
        return canvas, sha256(payload).hexdigest(), path


def _saved_reading(path, figure, raw):
    from utils.instrument_figures import find_reading_copy

    try:
        cached = find_reading_copy(path, figure)
        if cached is None:
            return None
        with Image.open(cached) as image:
            w, h = raw.size
            if raw.getexif().get(274, 1) in (5, 6, 7, 8):
                w, h = h, w
            if (image.format == 'PNG' and w <= image.width <= 2 * w and h <= image.height <= 2 * h
                    and image.width * image.height <= max(w * h, 16_000_000)
                    and abs(image.width * h - image.height * w) <= max(w, h)):
                return image.copy()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        pass
    return None


def reading_image(source, figure_id, project_dir, *, source_dir=None, enhanced=False):
    """Load the original asset for the editor; enhancement affects only the returned image."""
    from utils.instrument_figures import editor_figures
    from services.agent_skills.plugins.utopia_lab_tikz.assets.tools.clarify_crop import enhance_crop

    matches = [item for item in editor_figures(source) if item['id'] == figure_id]
    if len(matches) != 1:
        raise ValueError('找不到对应的题图，请重新载入。')
    figure = matches[0]
    path = _original_path(figure, project_dir, source_dir, source)
    with Image.open(path) as raw:
        if raw.width * raw.height > 48_000_000:
            raise ValueError('原图超过 4800 万像素。')
        if enhanced:
            if figure.get('readingSha256'):
                cached = _saved_reading(path, figure, raw)
                if cached is not None:
                    return cached, path
            kind = 'linework' if figure['kind'] == 'diagram' else 'photo'
            try:
                return enhance_crop(raw, kind=kind), path
            except ImageCms.PyCMSError as exc:
                raise ValueError('题图的颜色配置无法读取。') from exc
        display = ImageOps.exif_transpose(raw)
        if display.mode == 'CMYK':
            display = display.convert('RGB')
            display.info.pop('icc_profile', None)
        return display, path


def reading_png(image):
    stream = BytesIO()
    image.save(stream, format='PNG')
    return stream.getvalue()


@lru_cache(maxsize=6)
def _candidate_pdf(document):
    with TemporaryDirectory(prefix='utopia-instrument-') as work:
        result = compile_tex_preview(document, work, {}, timeout=45)
    if not result['ok']:
        raise ValueError(result.get('error') or '候选 TikZ 编译失败。')
    return result['pdf']


def _raster(candidate, size):
    import pymupdf
    # Match the actual size-preserving resizebox used in the exported question.
    document = _build_standalone_document(_embed(candidate)).replace('border=2mm', 'border=0pt', 1)
    with pymupdf.open(stream=_candidate_pdf(document), filetype='pdf') as pdf:
        if len(pdf) != 1:
            raise ValueError('候选图必须单独形成一页。')
        page = pdf[0]
        width, height = size
        scale = width / page.rect.width
        projected_height = page.rect.height * scale
        clip = pymupdf.Rect(0, 0, page.rect.width, min(page.rect.height, height / scale))
        pix = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip, colorspace=pymupdf.csRGB, alpha=False)
        canvas = Image.new('RGB', size, 'white')
        canvas.paste(Image.frombytes('RGB', (pix.width, pix.height), pix.samples), (0, 0))
        return canvas, abs(projected_height - height) <= 1


def _maxchannel(rgb):
    r, g, b = rgb.split()
    return ImageChops.lighter(ImageChops.lighter(r, g), b)


def _shift(mask, dx, dy):
    output = Image.new('L', mask.size)
    output.paste(mask, (dx, dy))
    return output


def _neighbors(mask):
    result = mask
    for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
        result = ImageChops.lighter(result, _shift(mask, dx, dy))
    return result


def _edges(rgb):
    width, height = rgb.size
    edges = Image.new('L', rgb.size)
    for dx, dy in ((1, 0), (0, 1)):
        if width <= dx or height <= dy:
            continue
        lhs = rgb.crop((dx, dy, width, height))
        rhs = rgb.crop((0, 0, width - dx, height - dy))
        difference = _maxchannel(ImageChops.difference(lhs, rhs)).point(lambda x: 255 if x >= 24 else 0)
        combined = Image.new('L', rgb.size)
        combined.paste(difference, (dx, dy))
        edges = ImageChops.lighter(edges, combined)
    return edges


def _boxes(roi, size):
    if roi is None or roi == []:
        return []
    if not isinstance(roi, (list, tuple)):
        raise ValueError('关键区域需要像素坐标数组。')
    boxes = [roi] if len(roi) == 4 and type(roi[0]) is int else roi
    if len(boxes) > 64:
        raise ValueError('一次最多核验 64 个局部区域。')
    result = []
    for box in boxes:
        if (not isinstance(box, (list, tuple)) or len(box) != 4 or not all(type(x) is int for x in box)
                or not (0 <= box[0] < box[2] <= size[0] and 0 <= box[1] < box[3] <= size[1])):
            raise ValueError('关键区域应为原图内的整数像素框 [左,上,右,下]。')
        result.append(tuple(box))
    return result


def _measure(original, candidate, boxes):
    delta = _maxchannel(ImageChops.difference(original, candidate))
    within = delta.point(lambda x: 255 if x <= 8 else 0)
    ref_edges, actual_edges = _edges(original), _edges(candidate)
    displaced = ImageChops.lighter(ImageChops.subtract(ref_edges, _neighbors(actual_edges)),
                                   ImageChops.subtract(actual_edges, _neighbors(ref_edges)))
    # Use the union of both ink masks with one-pixel dilation. Blank margins cannot mask errors.
    combined = ImageChops.darker(original, candidate)
    ink = _maxchannel(ImageOps.invert(combined)).point(lambda x: 255 if x > 8 else 0)
    foreground = _neighbors(ink)
    correct = ImageChops.darker(within, foreground)
    displaced = ImageChops.darker(displaced, foreground)
    regions = []
    for i, box in enumerate([(0, 0, *original.size), *boxes]):
        counts = [channel.crop(box).histogram()[255] for channel in (foreground, correct, displaced, ref_edges)]
        pixels, matching, missed, edges = counts
        fraction = matching / pixels if pixels else 0.0
        passed = bool(pixels and matching * 100 >= 95 * pixels and (not i or (edges and not missed)))
        regions.append(dict(name=f'关键区域 {i}' if i else '仪器前景', box=list(box), pixels=pixels,
                            fraction=fraction, displacedEdgePixels=missed, passed=passed))
    return regions


def compare_figure(source, figure_id, project_dir, *, source_dir=None, roi=None):
    result = dict(ok=False, passed=False, pixelFraction=0.0, contourWithinOne=False, originalPreview='',
                  candidatePreview='', overlayPreview='', dimensions=[], regions=[], message='')
    try:
        figures = [figure for figure in list_figures(source) if figure['id'] == figure_id]
        if len(figures) != 1:
            raise ValueError('找不到唯一的仪器图。')
        figure = figures[0]
        original, result['referenceSha256'], _path = _original(figure, project_dir, source_dir)
        result.update(originalPreview=_thumbnail(original), dimensions=list(original.size))
        if not figure['tikz']:
            raise ValueError('等待补绘候选 TikZ。')
        candidate_tex = figure['tikz']
        if '% UtopiaLabTikZ definitions ' in candidate_tex:
            from utils.lab_tikz import compact_lab_definitions
            candidate_tex = compact_lab_definitions(candidate_tex.replace('\r\n', '\n'))
        if not _valid_candidate(candidate_tex):
            raise ValueError('候选需使用独立的基础 TikZ 绘图命令和题库提供的仪器图元。')
        boxes = _boxes(roi, original.size)
        candidate, aligned = _raster(candidate_tex, original.size)
        regions = _measure(original, candidate, boxes)
        passed = bool(boxes) and aligned and all(region['passed'] for region in regions)
        message = '像素与关键轮廓通过，请核对刻度、方向和接线。' if passed else '尚未达到所选区域的像素或轮廓阈值。'
        if not aligned:
            message = '按原图宽度等比渲染后，高度与原图相差超过 1 像素，请调整 TikZ 边界。'
        elif not boxes:
            message = '请选择待核对的刻度、接线或关键轮廓区域。'
        result.update(ok=True, passed=passed, pixelFraction=regions[0]['fraction'], heightAligned=aligned,
                      contourWithinOne=bool(boxes) and all(r['displacedEdgePixels'] == 0 for r in regions[1:]),
                      candidatePreview=_thumbnail(candidate), overlayPreview=_thumbnail(Image.blend(original, candidate, .5)),
                      regions=regions, candidateSha256=sha256(candidate.tobytes()).hexdigest(),
                      candidateSourceSha256=candidate_digest(candidate_tex), message=message)
    except (OSError, ValueError, RuntimeError, ImageCms.PyCMSError) as error:
        result['message'] = str(error)
    return result


def _certify(source, figure_id, record, destination, *, sibling=False):
    record['figureId'] = figure_id
    data = (json.dumps(record, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode('utf-8')
    digest = sha256(data).hexdigest()
    filename = ('instrument-review-' if sibling else '') + digest + '.json'
    atomic_write_bytes(str(Path(destination) / filename), data)
    return _update(source, figure_id, status='verified', referenceSha256=record['referenceSha256'], recordSha256=digest)


def auto_verify_exact(source, resource_dir):
    """All pixels at source resolution must agree, including every label and unselected region."""
    try:
        figure, = list_figures(source)
        if figure['kind'] != 'diagram' or not figure['tikz']:
            return source
        original, reference_sha, path = _original(figure, resource_dir, resource_dir)
        actual, aligned = _raster(figure['tikz'], original.size)
        if not aligned or ImageChops.difference(original, actual).getbbox() or not _edges(original).getbbox():
            return source
        record = dict(passed=True, allPixelsIdentical=True, semanticsConfirmed=False,
                      method='exact-full-srgb-grid', pixelFraction=1.0, contourWithinOne=True,
                      dimensions=list(original.size), referenceSha256=reference_sha,
                      candidateSha256=sha256(actual.tobytes()).hexdigest(),
                      candidateSourceSha256=candidate_digest(figure['tikz']))
        return _certify(source, figure['id'], record, path.parent, sibling=True)
    except (OSError, RuntimeError, ValueError, ImageCms.PyCMSError):
        return source


def verify_figure(source, figure_id, project_dir, *, source_dir=None, roi=None, semantics_confirmed=False):
    if semantics_confirmed is not True:
        raise ValueError('签核需要人工确认刻度、读数、方向、部件和接线。')
    report = compare_figure(source, figure_id, project_dir, source_dir=source_dir, roi=roi)
    if not report['passed']:
        raise ValueError(report['message'])
    record = {key: value for key, value in report.items() if not key.endswith('Preview')}
    record.update(semanticsConfirmed=True, method='raster-rois-and-human-review')
    return _certify(source, figure_id, record, Path(project_dir) / '.runtime' / 'instrument-verification')
