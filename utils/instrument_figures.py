"""Pair editable instrument drawings with original pixels inside ordinary, portable TeX."""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import uuid4

from services.file_service import atomic_write_text


PAIR_INSTRUCTIONS = r"""
实验仪器图须保留原题刻度、读数、接口及器件相互位置。
题干、选项、答案和解析中的电学仪表（电流表、电压表、多用电表）、玻璃器皿（容量瓶、烧杯、分液漏斗）、
长度测量仪器（刻度尺、游标卡尺、螺旋测微器即千分尺）和双缝干涉装置及测量目镜均应定位原图。
依照图中轮廓、刻度与零位、接线、条纹位置及可辨认的真实读数绘制单个可编辑的原生 tikzpicture。清楚可复刻的仪器线稿默认在原位显示 TikZ，
格式为 [[INSTRUMENT:diagram]]原协议裁图标记+完整 tikzpicture[[/INSTRUMENT]]；原图可切回。
实物照片用 [[INSTRUMENT:photo]]，关键信息缺失、无法可靠复刻的线稿用 [[INSTRUMENT:unreproducible]]，
同样以 [[/INSTRUMENT]] 结束，保留真实裁图。照片默认显示原图。不得把可复刻的印刷示意图归作照片。
括住完整的那幅图，裁图区仍按原协议提供。用于附带候选的 TikZ 只用基础的 draw/path/node/fill/coordinate
和写明的数值；匹配实物的可用 \pic (a) {lab/beaker}; 等内置仪器，常用 ID 包括 ammeter、voltmeter、
volumetric-flask、separatory-funnel、ruler、vernier、micrometer、double-slit、fringe-eyepiece。
不写宏定义、文件命令、循环或导言。看不清关键刻度、指针、接线或条纹时只保留框内裁图标记，
让教师稍后补图；不得自行填写核验状态。
"""
_OPEN = re.compile(r'\[\[INSTRUMENT(?::(diagram|photo|unreproducible))?\]\]')
_CLOSE = '[[/INSTRUMENT]]'
PREFIX = '%<utopia-instrument '
_BLOCK = re.compile(
    r'\\if(?:true|false)%<utopia-instrument id=(?P<id>[a-f0-9]{32}) '
    r'mode=(?P<mode>inherit|original|tikz) status=(?P<status>verified|unverified) '
    r'proof=(?P<proof>-|[0-9a-f]{64})(?: ref=(?P<ref>[0-9a-f]{64}) record=(?P<record>[0-9a-f]{64}))?'
    r'(?: kind=(?P<kind>legacy|diagram|photo|unreproducible))?>\r?\n'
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


def _block(ident, mode, status, original, tikz, project_mode='auto', ref='', record='', kind='legacy'):
    verified = status == 'verified' and bool(tikz)
    visible = project_mode if mode == 'inherit' else mode
    switch = r'\iffalse' if _show_candidate(visible, kind, tikz) else r'\iftrue'
    proof = _digest(tikz) if verified else '-'
    evidence = f' ref={ref} record={record}' if verified and ref and record else ''
    return (f'{switch}{PREFIX}id={ident} mode={mode} status={status} proof={proof}{evidence} kind={kind}>\n'
            + original + '%\n' + r'\else%<utopia-vector>' + '\n' + _fit(original, tikz) + '\n'
            + r'\fi%</utopia-instrument>' + '\n')


_FIT = re.compile(r'\\resizebox\{[0-9.]+\\linewidth\}\{!\}\{%<utopia-fit>\r?\n(.*?)\r?\n\}%</utopia-fit>\Z', re.S)


def _fit(original, tikz):
    width = re.search(r'\bwidth=([0-9.]+\\linewidth)\b', original)
    if width and tikz:
        return r'\resizebox{' + width[1] + '}{!}{%<utopia-fit>\n' + tikz + '\n}%</utopia-fit>'
    return tikz


def substitute_crop(source, crop_pattern, pairs, reference, *, resource_dir=None):
    pieces = []
    previous_end = 0
    for crop in crop_pattern.finditer(source):
        original = reference(crop)
        if crop.start() in pairs:
            start, end, tikz, kind = pairs[crop.start()]
            result = _block(uuid4().hex, 'inherit', 'unverified', original, tikz, kind=kind)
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
    wrapped = _FIT.fullmatch(data['tikz'])
    if wrapped:
        data['tikz'] = wrapped[1]
    data['referenceSha256'], data['recordSha256'] = match['ref'], match['record']
    if data['status'] == 'verified' and (not data['tikz'] or not match['ref'] or not match['record']
                                         or match['proof'] != _digest(data['tikz'])):
        data['status'] = 'unverified'
    return data


def figure_attachments(figure, project_dirs, original_dirs):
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
        for filename, data in figure_attachments(figure, [project_dir] if project_dir else [], original_dirs):
            target = Path(destination) / filename
            if not target.is_file():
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
                     ref=data.get('referenceSha256'), record=data.get('recordSha256'), kind=data['kind'])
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
                          data['referenceSha256'], data['recordSha256'], data['kind'])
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
