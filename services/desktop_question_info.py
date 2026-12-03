"""Standard question fields for desktop intake drafts and bank exports."""
import re

from services.desktop_file_info import _FIELDS, _META, _updated_fields, update_question_label
from services.question_type_service import infer_question_type, require_question_type
from services.tex_import_service import _header, _mask_comments, parse_tex_questions, repair_problem_headers
from utils.latex_ops import parse_meta_data


def paper_name(value):
    if value in ('待填写', '未命名草稿', '未命名文稿', '剪贴板图片', 'PDF导入') or re.search(
            r'\.(?:png|jpe?g|webp|bmp|gif|tiff?|pdf|tex)$', value, re.I):
        return ''
    return value


def question_fields(source, defaults, filename, pending=None):
    if not source.strip():
        return [pending or dict(year='', paperType=defaults['paper_type'], paper=paper_name(defaults['paper']),
                                number=defaults['number'], subject='', kind='', tags='')]
    records = []
    for question in parse_tex_questions(source, filename, defaults):
        meta, _ = parse_meta_data(question.content)
        paper = paper_name(question.paper)
        year = '' if question.year == '待填写' else question.year
        subject = '' if question.subject == '未分类' and not (year and paper) else question.subject
        records.append(dict(year=year, paperType=question.paper_type, paper=paper, number=question.number,
                            subject=subject,
                            tags=meta.get('标签', ''), kind=infer_question_type(question.content, question.subject)))
    return records


def validate_question_fields(requested, previous, chapters, *, require_all=False):
    if not isinstance(requested, list) or len(requested) != len(previous):
        raise ValueError('草稿中的题目数量已变化，请重新打开题目信息。')
    result = []
    for index, (fields, old) in enumerate(zip(requested, previous), 1):
        if not isinstance(fields, dict) or fields.keys() != old.keys():
            raise ValueError(f'第 {index} 道题的题目信息不完整。')
        if not require_all and fields == old:
            result.append(None)
            continue
        try:
            # Validate even unmodified values before they become a filename.
            values = {key: fields[key] for key in (*_FIELDS, 'tags')}
            updated = _updated_fields(values, dict.fromkeys(values))
            if any(subject not in chapters for subject in updated['subject'].split('，')):
                raise ValueError('请选择化学知识板块或题库中已有的自定义板块。')
            if not paper_name(updated['paper']):
                raise ValueError('请填写试卷名称。')
            if not re.fullmatch('[0-9]+', updated['number']) and updated['number'] != old['number']:
                raise ValueError('原卷题号必须是数字。')
            if len('-'.join(updated[key] for key in _FIELDS)) > 240:
                raise ValueError('生成的题目文件名太长，请缩短试卷名称或知识板块。')
            updated['kind'] = require_question_type(fields['kind'])
        except ValueError as error:
            raise ValueError(f'第 {index} 道题：{error}') from None
        result.append(updated)
    return result


def _labels(prefix, fields):
    # Keep comments, IDs, and unrelated label fields in their original positions.
    for key, value in (('题型', fields['kind']), ('标签', fields['tags'])):
        prefix = update_question_label(prefix, key, value)
    return prefix


def _rewrite_section(source, updates):
    masked = _mask_comments(source)
    document = re.search(r'\\begin\{document\}', masked)
    if document:
        end = masked.index(r'\end{document}', document.end())
        body = source[document.end():end]
        updated = _rewrite_section(body, updates)
        preamble = source[:document.start()]
        if body != updated and r'\begin{problem}' not in masked[document.end():end]:
            # Plain standalone uploads may use article/ctexart. Supply the bank
            # heading only when their class has no problem environment of its own.
            preamble += (r'\ProvideDocumentEnvironment{problem}{m m m m m}'
                         r'{\par\noindent\textbf{【#1~~#3，#4】}\par}{\par}' + '\n')
        return preamble + document[0] + updated + source[end:]

    markers = list(re.finditer(r'\\(begin|end)\{problem\}', masked))
    if not markers:
        fields = next(updates)
        if fields is None:
            return source
        # A plain intake fragment can already have a label block and solutions.
        # Insert the question environment around its stem only.
        meta = _META.search(source)
        start = meta.end() if meta else 0
        answer = re.search(r'\\begin\{(?:answer|solutions?)\}', masked[start:])
        end = start + answer.start() if answer else len(source)
        prefix = _labels(source[:start] + '\n', fields)
        header = r'\begin{problem}' + ''.join('{' + fields[key] + '}' for key in _FIELDS)
        return prefix + '\n' + header + '\n' + source[start:end] + '\n' + r'\end{problem}' + '\n' + source[end:]

    pieces = []
    previous = 0
    for opening, closing in zip(markers[::2], markers[1::2]):
        fields = next(updates)
        if fields is None:
            pieces.append(source[previous:closing.end()])
        else:
            prefix = source[previous:opening.start()]
            label = _META.search(prefix)
            pos = label.start() if label else len(prefix)
            pieces.append(prefix[:pos])
            if (pos or previous) and not prefix[:pos].endswith('\n'):
                pieces.append('\n')
            pieces.append(_labels(prefix[pos:], fields))
            block = repair_problem_headers(source[opening.start():closing.end()])
            body_start = _header(block, len(opening[0]))[1]
            pieces.append(opening[0] + ''.join('{' + fields[key] + '}' for key in _FIELDS) + block[body_start:])
        previous = closing.end()
    return ''.join(pieces) + source[previous:]


def rewrite_draft_questions(source, fields):
    """Edit question headers in place, preserving document wrappers and answer bodies."""
    updates = iter(fields)
    delimiters = list(re.finditer(r'(?m)^---[^\n]+\.tex---\s*$', source))
    if not delimiters:
        return _rewrite_section(source, updates)
    pieces = [source[:delimiters[0].start()]]
    for index, delimiter in enumerate(delimiters):
        end = delimiters[index + 1].start() if index + 1 < len(delimiters) else len(source)
        pieces.extend((delimiter[0], _rewrite_section(source[delimiter.end():end], updates)))
    return ''.join(pieces)
