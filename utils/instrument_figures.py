"""Pair editable instrument drawings with original pixels inside ordinary, portable TeX."""
from __future__ import annotations

from collections import OrderedDict
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from itertools import count
import json
import logging
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from threading import Lock
from uuid import uuid4

from services.file_service import atomic_write_text


PAIR_INSTRUCTIONS = (
    '题干、选项、答案、解析的仪器图原位标记。每幅用下列起始标记，紧接原协议裁图标记，以 [[/INSTRUMENT]] 结束。'
    '可复刻线稿用 [[INSTRUMENT:diagram]]，裁图标记后写单个可编辑 tikzpicture，按本库图元参数或基础路径重绘。'
    '实物或显微照片用 [[INSTRUMENT:photo]]，关键细节无法复刻的仪器用 [[INSTRUMENT:unreproducible]]；'
    '若原图明显模糊，分别改用 [[INSTRUMENT:photo-blurred]]、[[INSTRUMENT:unreproducible-blurred]]，'
    '仅放裁图标记。后台另存清晰化阅读图，正文和验收用原图。核对数量、刻度读数、接线、液面、引线落点和卷面小字。'
    '模糊线稿按原裁框画清楚，看不清处勿猜。禁写核验状态、宏定义、循环、外部文件或导言。')
_OPEN = re.compile(r'\[\[INSTRUMENT(?::(diagram|(?:photo|unreproducible)(?:-blurred)?))?\]\]')
_CLOSE = '[[/INSTRUMENT]]'
PREFIX = '%<utopia-instrument '
_BLOCK = re.compile(
    r'\\if(?:true|false)%<utopia-instrument id=(?P<id>[a-f0-9]{32}) '
    r'mode=(?P<mode>inherit|original|tikz) status=(?P<status>verified|unverified) '
    r'proof=(?P<proof>-|[0-9a-f]{64})(?: ref=(?P<ref>[0-9a-f]{64}) record=(?P<record>[0-9a-f]{64}))?'
    r'(?: kind=(?P<kind>legacy|diagram|photo|unreproducible))?(?: reading=(?P<reading>[0-9a-f]{64}))?>\r?\n'
    r'(?P<original>[^\r\n]+)%\r?\n\\else%<utopia-vector>\r?\n'
    r'(?P<tikz>.*?)\r?\n\\fi%</utopia-instrument>(?:\r?\n|$)', re.S,
)
_PICTURE = re.compile(r'\\begin\{tikzpicture\}.*?\\end\{tikzpicture\}\Z', re.S)
_CONTROL = re.compile(r'\\([A-Za-z@]+|.)', re.S)
_COMMANDS = frozenset("""
begin end draw path node fill filldraw coordinate clip shade shadedraw pic UtopiaMeter
tiny scriptsize footnotesize small normalsize large Large bfseries itshape rmfamily
textbf textit textrm textsf textnormal mathrm mathit mathbf mathsf left right
frac sqrt circ degree times bullet pm mp cdot Omega omega alpha beta gamma delta
theta lambda mu pi sigma phi Phi Delta ell le ge leq geq approx sin cos log ln
quad qquad num thinspace linewidth
""".split())


def _valid_candidate(candidate):
    if not candidate:
        return True
    if (len(candidate) > 100_000 or not _PICTURE.fullmatch(candidate)
            or candidate.count(r'\begin{tikzpicture}') != 1 or '^^' in candidate
            or re.search(r'(?<!\\)%', candidate) or '#' in candidate or '\x00' in candidate
            or '<utopia-' in candidate or '.code' in candidate or '.style' in candidate
            or '.initial' in candidate or '/utils/exec' in candidate or 'execute at' in candidate
            or re.search(r'\b(?:file|external|gnuplot|input|write|read|includegraphics)\b', candidate, re.I)):
        return False
    commands = _CONTROL.findall(candidate)
    if any(cmd not in _COMMANDS and cmd not in ('%', ',', ';', ' ', '_', '{', '}', '$', '!') for cmd in commands):
        return False
    depth = 0
    for brace in re.findall(r'(?<!\\)[{}]', candidate):
        depth += 1 if brace == '{' else -1
        if depth < 0:
            return False
    if depth:
        return False
    environments = re.findall(r'\\(begin|end)\s*\{([^{}]+)\}', candidate)
    stack = []
    for direction, name in environments:
        if direction == 'begin' and name in ('scope', 'tikzpicture'):
            stack.append(name)
        elif direction == 'end' and stack and stack.pop() == name:
            continue
        else:
            return False
    return not stack


def read_pair_requests(source, crop_pattern):
    """Index candidates by the original crop token offset without changing either OCR protocol."""
    if PREFIX in source or '</utopia-instrument>' in source or '<utopia-vector>' in source:
        raise ValueError('识别结果包含保留的仪器核验标记。')
    pairs = {}
    position = 0
    while True:
        token = _OPEN.search(source, position)
        start, closing = source.find('[[INSTRUMENT', position), source.find(_CLOSE, position)
        if start == closing == -1:
            break
        if not token or token.start() != start or start < 0 or closing < start:
            raise ValueError('仪器双份标记未正确配对。')
        body_start = token.end()
        body_start += len(source[body_start:closing]) - len(source[body_start:closing].lstrip())
        crop = crop_pattern.match(source, body_start)
        if not crop or crop.end() > closing or '[[INSTRUMENT' in source[body_start:closing]:
            raise ValueError('每个仪器标记内需要一个真实裁图位置。')
        candidate = source[crop.end():closing].strip()
        if crop_pattern.search(source, crop.end(), closing):
            raise ValueError('每幅仪器图需要独立的裁图区域。')
        # A failed candidate must never suppress a valid original or reach TeX.
        candidate = candidate if _valid_candidate(candidate) else ''
        kind = token[1] or 'legacy'
        if kind.endswith('-blurred'):
            candidate = ''
        if kind == 'diagram' and not candidate:
            kind = 'unreproducible'
        pairs[crop.start()] = (start, closing + len(_CLOSE), candidate, kind)
        position = closing + len(_CLOSE)
    return pairs


def safe_ocr_body(source, crop_pattern, pairs):
    """Keep all ordinary OCR text under its existing checks; discard a rejected candidate before those checks."""
    for offset, (start, end, tikz, _kind) in reversed(list(pairs.items())):
        token = crop_pattern.match(source, offset)
        source = source[:start] + token[0] + tikz + source[end:]
    return source


def _digest(tikz):
    return sha256(tikz.replace('\r\n', '\n').encode('utf-8')).hexdigest()


def _embed(source):
    if 'lab/' in source or r'\UtopiaMeter' in source:
        from utils.lab_tikz import embed_lab_definitions
        return embed_lab_definitions(source)
    return source


def candidate_digest(source):
    # A library definition change can alter the rendered figure without changing its \pic invocation.
    return _digest(_embed(source))


@lru_cache(maxsize=128)
def _compiled_candidate(candidate):
    if not candidate:
        return False
    if '% UtopiaLabTikZ definitions ' in candidate:
        from utils.lab_tikz import compact_lab_definitions
        candidate = compact_lab_definitions(candidate.replace('\r\n', '\n'))
    if not _valid_candidate(candidate):
        return False
    from services.instrument_comparison import _candidate_pdf
    from utils.tikz_ops import _build_standalone_document
    try:
        _candidate_pdf(_build_standalone_document(_embed(candidate)).replace('border=2mm', 'border=0pt', 1))
        return True
    except (ValueError, RuntimeError, OSError):
        return False


def _show_candidate(mode, kind, tikz):
    return (mode == 'tikz' or (mode == 'auto' and kind == 'diagram')) and _compiled_candidate(tikz)


def _block(ident, mode, status, original, tikz, project_mode='auto', ref='', record='', kind='legacy', reading=''):
    verified = status == 'verified' and bool(tikz)
    visible = project_mode if mode == 'inherit' else mode
    switch = r'\iffalse' if _show_candidate(visible, kind, tikz) else r'\iftrue'
    proof = _digest(tikz) if verified else '-'
    evidence = f' ref={ref} record={record}' if verified and ref and record else ''
    attachment = f' reading={reading}' if reading else ''
    return (f'{switch}{PREFIX}id={ident} mode={mode} status={status} proof={proof}{evidence} kind={kind}{attachment}>\n'
            + original + '%\n' + r'\else%<utopia-vector>' + '\n' + _fit(original, tikz) + '\n'
            + r'\fi%</utopia-instrument>' + '\n')


_FIT = re.compile(r'\\resizebox\{[0-9.]+\\linewidth\}\{!\}\{%<utopia-fit>\r?\n(.*?)\r?\n\}%</utopia-fit>\Z', re.S)


def _fit(original, tikz):
    width = re.search(r'\bwidth=([0-9.]+\\linewidth)\b', original)
    if width and tikz:
        return r'\resizebox{' + width[1] + '}{!}{%<utopia-fit>\n' + tikz + '\n}%</utopia-fit>'
    return tikz


_READING_SOURCE = 'UtopiaReadingSource-v1'
# Two PDF attempts use different transaction directories. Retain only small successful views across attempts.
_READING_PNGS = OrderedDict()
_READING_LOCK = Lock()


def _cached_reading_copy(directory, digest):
    """Accept only a complete PNG produced by this enhancement for these exact source bytes."""
    from PIL import Image

    stem = 'instrument-reading-' + digest
    for path in (directory / (stem + '.png'), *directory.glob(stem + '-*.png')):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            with Image.open(path) as cached:
                if cached.format == 'PNG' and cached.info.get(_READING_SOURCE) == digest:
                    cached.verify()
                    return path
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
            continue
    return None


def find_reading_copy(original_path, figure):
    """Find a packaged reading view for the current original, including after an outside edit."""
    digest = figure.get('readingSha256')
    if digest and sha256(Path(original_path).read_bytes()).hexdigest() == digest:
        return _cached_reading_copy(Path(original_path).parent, digest)
    return None


def _publish_reading_copy(directory, digest, data):
    """Publish a complete PNG, preserving any files already occupying a candidate name."""
    temporary = None
    try:
        for index in count(1):
            suffix = '' if index == 1 else f'-{index}'
            target = directory / f'instrument-reading-{digest}{suffix}.png'
            if target.is_symlink():
                continue
            if target.exists():
                if target.is_file() and target.read_bytes() == data:
                    return target
                continue
            if temporary is None:
                with NamedTemporaryFile(prefix='.reading-', suffix='.tmp', dir=directory, delete=False) as f:
                    temporary = Path(f.name)
                    f.write(data)
            try:
                if os.name == 'nt':
                    os.rename(temporary, target)  # Windows rename fails if the name already exists.
                else:
                    os.link(temporary, target)
                return target
            except FileExistsError:
                if not target.is_symlink() and target.is_file() and target.read_bytes() == data:
                    return target
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _reading_png(digest, data):
    from PIL import Image, PngImagePlugin
    from services.agent_skills.plugins.utopia_lab_tikz.assets.tools.clarify_crop import enhance_crop

    with _READING_LOCK:
        if digest in _READING_PNGS:
            _READING_PNGS.move_to_end(digest)
            return _READING_PNGS[digest]
    with Image.open(BytesIO(data)) as original:
        if original.width * original.height > 48_000_000:
            raise ValueError('原图超过 4800 万像素。')
        preview = enhance_crop(original, kind='photo')
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text(_READING_SOURCE, digest)
    out = BytesIO()
    preview.save(out, 'PNG', pnginfo=metadata)
    png = out.getvalue()
    if len(png) <= 4_000_000:
        with _READING_LOCK:
            _READING_PNGS[digest] = png
            if len(_READING_PNGS) > 4:
                _READING_PNGS.popitem(last=False)
    return png


def _ensure_reading_copy(path, digest, data):
    """A reading aid is optional. Failure must leave the crop and the imported question usable."""
    try:
        return _cached_reading_copy(path.parent, digest) or _publish_reading_copy(
            path.parent, digest, _reading_png(digest, data))
    except Exception:
        logging.getLogger(__name__).warning('题图阅读副本生成失败，已保留原图 %s', path, exc_info=True)
        return None


def _request_reading_copy(original, resource_dir):
    from utils.image_assets import graphics_references, resolve_image
    try:
        ref, = graphics_references(original)
        path = resolve_image(ref['path'], resource_dir)
        if not path.is_relative_to(Path(resource_dir).resolve()):
            return ''
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        _ensure_reading_copy(path, digest, data)
        return digest
    except (OSError, ValueError):
        logging.getLogger(__name__).warning('未能读取题图以生成阅读副本 %s', original, exc_info=True)
        return ''


def substitute_crop(source, crop_pattern, pairs, reference, *, resource_dir=None):
    pieces = []
    previous_end = 0
    for crop in crop_pattern.finditer(source):
        original = reference(crop)
        if crop.start() in pairs:
            start, end, tikz, kind = pairs[crop.start()]
            blurred = kind.endswith('-blurred')
            kind = kind.removesuffix('-blurred')
            reading = _request_reading_copy(original, resource_dir) if blurred and resource_dir is not None else ''
            result = _block(uuid4().hex, 'inherit', 'unverified', original, tikz, kind=kind, reading=reading)
            if resource_dir is not None and kind == 'diagram' and result.startswith(r'\iffalse'):
                from services.instrument_comparison import auto_verify_exact
                result = auto_verify_exact(result, resource_dir)
        else:
            start, end, result = crop.start(), crop.end(), original
        pieces.extend((source[previous_end:start], result))
        previous_end = end
    pieces.append(source[previous_end:])
    return ''.join(pieces)


def _data(match):
    data = {name: match[name] for name in ('id', 'mode', 'status', 'original', 'tikz')}
    data['kind'] = match['kind'] or 'legacy'
    if match['reading']:
        data['readingSha256'] = match['reading']
    wrapped = _FIT.fullmatch(data['tikz'])
    if wrapped:
        data['tikz'] = wrapped[1]
    data['referenceSha256'], data['recordSha256'] = match['ref'], match['record']
    if data['status'] == 'verified' and (not data['tikz'] or not match['ref'] or not match['record']
                                         or match['proof'] != _digest(data['tikz'])):
        data['status'] = 'unverified'
    return data


def figure_attachments(figure, project_dirs, original_dirs):
    from utils.image_assets import graphics_references
    original_dirs = tuple(Path(folder) for folder in original_dirs)
    digest = figure.get('readingSha256')
    if digest:
        refs = graphics_references(figure['original'])
        if len(refs) == 1:
            for directory in original_dirs:
                path = directory / Path(refs[0]['path']).name
                try:
                    if path.is_symlink() or not path.is_file():
                        continue
                    data = path.read_bytes()
                    if sha256(data).hexdigest() != digest:
                        continue
                    cached = next((p for d in original_dirs if (p := _cached_reading_copy(d, digest))), None)
                    preview = cached or _ensure_reading_copy(path, digest, data)
                    if preview is not None:
                        yield preview.name, preview.read_bytes()
                    break
                except OSError:
                    continue
    candidate, record = figure['tikz'], figure['recordSha256']
    if candidate:
        filename = 'instrument-' + figure['id'] + '-' + _digest(candidate)[:12] + '.tex'
        yield filename, (_embed(candidate) + '\n').encode('utf-8')
    if record and figure['status'] == 'verified':
        filename = 'instrument-review-' + record + '.json'
        paths = [Path(folder) / filename for folder in original_dirs]
        paths.extend(Path(folder) / '.runtime' / 'instrument-verification' / (record + '.json')
                     for folder in project_dirs)
        for original in paths:
            if original.is_file():
                data = original.read_bytes()
                if sha256(data).hexdigest() == record:
                    yield filename, data
                    break


def save_vector_copies(source, destination, *, project_dir=None, original_dirs=()):
    """Keep a standalone editable sibling next to each packaged original; the inline copy is canonical."""
    from services.file_service import atomic_write_bytes
    for figure in list_figures(source):
        for filename, data in figure_attachments(figure, [project_dir] if project_dir else [],
                                                 (Path(destination), *original_dirs)):
            target = Path(destination) / filename
            if filename.startswith('instrument-reading-'):
                try:
                    _publish_reading_copy(target.parent, figure['readingSha256'], data)
                except OSError:
                    logging.getLogger(__name__).warning('未能复制阅读图，已保留原图 %s', target, exc_info=True)
            elif not target.is_file():
                atomic_write_bytes(str(target), data)


def _resolved_status(data, source, project_dir, source_dir=None, search_dirs=()):
    if data['status'] != 'verified' or project_dir is None:
        return data
    from .image_assets import graphics_references, resolve_image
    refs = graphics_references(data['original'])
    if len(refs) == 1:
        for root in (project_dir, *search_dirs):
            try:
                img = resolve_image(refs[0]['path'], root, source_dir, source)
                if sha256(img.read_bytes()).hexdigest() == data['referenceSha256']:
                    receipt = data['recordSha256']
                    paths = [img.parent / ('instrument-review-' + receipt + '.json')]
                    paths.extend(Path(folder) / '.runtime' / 'instrument-verification' / (receipt + '.json')
                                 for folder in (project_dir, *search_dirs))
                    for path in paths:
                        if not path.is_file():
                            continue
                        payload = path.read_bytes()
                        if sha256(payload).hexdigest() != receipt:
                            continue
                        report = json.loads(payload)
                        if (isinstance(report, dict) and report.get('passed') is True
                                and (report.get('semanticsConfirmed') is True or report.get('allPixelsIdentical') is True)
                                and report.get('figureId') == data['id']
                                and report.get('candidateSourceSha256') == candidate_digest(data['tikz'])
                                and report.get('referenceSha256') == data['referenceSha256']):
                            return data
                break
            except (ValueError, OSError):
                continue
    data['status'] = 'unverified'
    return data


def list_figures(source, *, project_dir=None, source_dir=None):
    return [_resolved_status(_data(match), source, project_dir, source_dir)
            for match in _BLOCK.finditer(source)] if PREFIX in source else []


def editor_figures(source, *, project_dir=None, source_dir=None):
    """Include unwrapped images in the reading controls without changing portable TeX."""
    from utils.image_assets import graphics_references

    pairs = list(_BLOCK.finditer(source))
    items = [(m.start(), _resolved_status(_data(m), source, project_dir, source_dir)) for m in pairs]
    index = 0
    for ref in graphics_references(source):
        while index < len(pairs) and pairs[index].end() <= ref['start']:
            index += 1
        if index < len(pairs) and pairs[index].start() <= ref['start']:
            continue
        if Path(ref['path']).suffix.lower() not in ('', '.png', '.jpg', '.jpeg'):
            continue
        items.append((ref['start'], dict(id=f"image-{ref['start']}", original=ref['code'],
                                        kind='photo', previewOnly=True)))
    return [item for _, item in sorted(items, key=lambda pair: pair[0])]


def _update(source, figure_id, **changes):
    matches = [m for m in _BLOCK.finditer(source) if m['id'] == figure_id]
    if len(matches) != 1:
        raise ValueError('找不到唯一的仪器图，请重新载入题目。')
    match = matches[0]
    data = _data(match)
    data.update(changes)
    if data['status'] == 'verified' and not data['tikz'].strip():
        raise ValueError('该图尚无可核验的 TikZ。')
    updated = _block(data['id'], data['mode'], data['status'], data['original'], data['tikz'],
                     ref=data.get('referenceSha256'), record=data.get('recordSha256'), kind=data['kind'],
                     reading=data.get('readingSha256'))
    return source[:match.start()] + updated + source[match.end():]


def set_figure_mode(source, figure_id, mode):
    if mode not in ('inherit', 'original', 'tikz'):
        raise ValueError('图版必须是 inherit、original 或 tikz。')
    return _update(source, figure_id, mode=mode)


def set_figure_kind(source, figure_id, kind):
    if kind not in ('diagram', 'photo', 'unreproducible'):
        raise ValueError('仪器图应为可复刻线稿、实物照片或无法可靠复刻。')
    return _update(source, figure_id, kind=kind)


def set_figure_status(source, figure_id, status):
    if status != 'unverified':
        raise ValueError('签核前需完成原图像素比对并确认仪器语义。')
    return _update(source, figure_id, status=status)


def render_figures(source, mode, *, portable=False, project_dir=None, source_dir=None, search_dirs=()):
    """Portable mode keeps both alternatives in editable TeX and fixes the selected branch."""
    if PREFIX not in source:
        return _embed(source)
    if mode not in ('auto', 'original', 'tikz'):
        raise ValueError('项目图版必须是 auto、original 或 tikz。')
    def render(match):
        data = _resolved_status(_data(match), source, project_dir, source_dir, search_dirs)
        if portable:
            return _block(data['id'], data['mode'], data['status'], data['original'], _embed(data['tikz']), mode,
                          data['referenceSha256'], data['recordSha256'], data['kind'], data.get('readingSha256'))
        selected = mode if data['mode'] == 'inherit' else data['mode']
        return data['tikz'] if _show_candidate(selected, data['kind'], data['tikz']) else data['original']
    return _embed(_BLOCK.sub(render, source))


def get_project_mode(project_dir):
    path = Path(project_dir) / '.runtime' / 'instrument-figure-mode.txt'
    try:
        mode = path.read_text(encoding='utf-8').strip()
        return mode if mode in ('auto', 'original', 'tikz') else 'auto'
    except FileNotFoundError:
        return 'auto'


def set_project_mode(project_dir, mode):
    if mode not in ('auto', 'original', 'tikz'):
        raise ValueError('项目图版必须是 auto、original 或 tikz。')
    path = Path(project_dir) / '.runtime' / 'instrument-figure-mode.txt'
    atomic_write_text(str(path), mode + '\n')
