import base64
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
from threading import Event
import time

import pymupdf
import pytest
from PIL import Image

from services import desktop_library, desktop_revision, desktop_workspace, pdf_import_service
from services.local_process import run
from utils.image_assets import graphics_references


def wait_task(get, queued):
    for _ in range(240):
        task = get({'id': queued['taskId']})
        if task['status'] not in ('queued', 'running'):
            return task
        time.sleep(0.05)
    pytest.fail(f'task timed out: {queued}')


@pytest.fixture
def workspace(tmp_path):
    library = tmp_path / 'bank'
    (library / 'chapters').mkdir(parents=True)
    workbench = desktop_workspace.DesktopWorkspace(library, tmp_path / 'state')
    yield workbench
    workbench.jobs.close()


def test_question_info_replaces_clipboard_placeholders_and_refreshes_preview(workspace, monkeypatch):
    from services.question_type_service import QUESTION_TYPES
    from utils.core_config import SUBJECTS

    old_header = r'\begin{problem}{待填写}{M}{剪贴板图片.png}{5}{未分类}'
    body = r'已知物质的量为 $n$，求粒子数。\end{problem}' + '\n' + r'\begin{answer}$nN_A$\end{answer}'
    draft = workspace.create({'title': '剪贴板图片.png', 'source': old_header + '\n' + body})
    request = {'id': draft['id'], 'revision': draft['revision']}
    get_info = workspace.handlers['workspace.questionInfo']
    save_info = workspace.handlers['workspace.saveQuestionInfo']
    form = get_info(request)
    [question] = form['questions']
    assert (question['year'], question['paper'], question['number'], question['subject']) == ('', '', '5', '')
    assert 'QJ' in form['paperTypes'] and set(form['questionTypes']) == set(QUESTION_TYPES)
    revised = dict(question, year='2026', paperType='QJ', paper='综合测验', subject=SUBJECTS[0])

    for field, invalid in [('year', '26'), ('paper', ''), ('number', '第5题'), ('subject', '非本题库板块')]:
        with pytest.raises(ValueError):
            save_info({**request, 'questions': [{**revised, field: invalid}]})
    assert workspace.open(request)['source'] == draft['source']

    monkeypatch.setattr(desktop_workspace, 'compile_tex_preview', lambda *args, **kwargs: {
        'ok': True, 'pdf': b'%PDF-1.4', 'log': 'mock compile',
    })
    assert wait_task(workspace.jobs.get, workspace.compile(request))['status'] == 'succeeded'
    assert workspace.open(request)['previewCurrent']
    edited = save_info({**request, 'questions': [revised]})
    expected_header = r'\begin{problem}{2026}{QJ}{综合测验}{5}' + '{' + SUBJECTS[0] + '}'
    assert expected_header in edited['source'] and body in edited['source']
    assert not edited['previewCurrent'] and edited['revision'] > request['revision']
    with pytest.raises(ValueError, match='新版本'):
        save_info({**request, 'questions': [revised]})
    latest = {'id': draft['id'], 'revision': edited['revision']}
    assert get_info(latest)['questions'] == [revised]
    compiled = wait_task(workspace.jobs.get, workspace.compile(latest))
    assert compiled['result']['source'] == edited['source'] and workspace.open(latest)['previewCurrent']


@pytest.mark.parametrize('image_input', [True, False], ids=['image', 'pdf'])
def test_question_info_prefilled_before_first_recognition(workspace, tmp_path, monkeypatch, image_input):
    from services.question_type_service import QUESTION_TYPES
    from utils.core_config import SUBJECTS

    original = tmp_path / '原卷.pdf'
    with pymupdf.open() as pdf:
        pdf.new_page()
        pdf.save(original)
    document = workspace.create({'path': str(original), **({'inputKind': 'image'} if image_input else {})})
    request = {'id': document['id'], 'revision': document['revision']}
    get_info = workspace.handlers['workspace.questionInfo']
    save_info = workspace.handlers['workspace.saveQuestionInfo']
    [fields] = get_info(request)['questions']
    fields.update(year='2026', paperType='G', paper='入学测试', number='15', subject=SUBJECTS[0],
                  kind=QUESTION_TYPES[1], tags='课后复习')
    pending = save_info({**request, 'questions': [fields]})
    assert pending['source'] == '' and get_info({'id': pending['id']})['questions'] == [fields]

    def recognize(_pdf, *, defaults, **options):
        assert options['image_input'] == image_input and defaults['number'] == fields['number']
        return r'\begin{problem}{2026}{G}{入学测试}{1}{未分类}识别出的题干。\end{problem}'

    monkeypatch.setattr(desktop_workspace, 'import_pdf', recognize)
    task = wait_task(workspace.jobs.get, workspace.reconstruct({'id': document['id']}))
    assert task['status'] == 'succeeded', task
    recognized = task['result']
    latest = {'id': document['id'], 'revision': recognized['revision']}
    assert not recognized['proposals'] and '识别出的题干。' in recognized['source']
    assert get_info(latest)['questions'] == [fields]
    changed = dict(fields, number='16', tags='复核完成')
    edited = save_info({**latest, 'questions': [changed]})
    assert get_info({**latest, 'revision': edited['revision']})['questions'] == [changed]


@pytest.mark.parametrize('save_draft_first', [True, False])
def test_question_info_exports_each_question_with_its_own_header_and_index(workspace, monkeypatch, save_draft_first):
    from services import operation_log
    from services.question_type_service import QUESTION_TYPES
    from utils import csv_ops, question_index
    from utils.core_config import SUBJECTS

    chapters = workspace.library / 'chapters'
    index = workspace.library / 'utils' / '题库索引表.csv'
    monkeypatch.setattr(desktop_workspace, 'CHAPTERS_DIR', str(chapters))
    monkeypatch.setattr(csv_ops, 'CHAPTERS_DIR', str(chapters))
    monkeypatch.setattr(csv_ops, 'CSV_INDEX_PATH', str(index))
    monkeypatch.setattr(operation_log, 'OPERATION_LOG_PATH', str(index.with_suffix('.operations.sqlite3')))
    question_index.ensure_index(index, bootstrap_from_tex=False)

    first, second = SUBJECTS[:2]
    source = (
        '% 保留导言区与注释\n' + r'\documentclass{article}\begin{document}' + '\n'
        + rf'\begin{{problem}}{{2024}}{{M}}{{原卷}}{{3}}{{{first}}}第一问。\end{{problem}}' + '\n'
        + r'\begin{solutions}第一问的推导。\end{solutions}' + '\n'
        + rf'\begin{{problem}}{{2025}}{{G}}{{另一卷}}{{9}}{{{second}}}第二问。\end{{problem}}' + '\n'
        + r'\end{document}'
    )
    draft = workspace.create({'title': '批量录入', 'source': source})
    request = {'id': draft['id'], 'revision': draft['revision']}
    questions = workspace.handlers['workspace.questionInfo'](request)['questions']
    assert [(q['paper'], q['number']) for q in questions] == [('原卷', '3'), ('另一卷', '9')]
    questions[0].update(paper='修订卷', number='4', subject=f'{first}，{second}', tags='首题标签', kind=QUESTION_TYPES[0])
    questions[1].update(tags='次题标签', kind=QUESTION_TYPES[-1])
    if save_draft_first:
        edited = workspace.handlers['workspace.saveQuestionInfo']({**request, 'questions': questions})
        assert source.splitlines()[0] in edited['source'] and r'\end{document}' in edited['source']
        assert r'\begin{solutions}第一问的推导。\end{solutions}' in edited['source']
        queued = workspace.export({**request, 'revision': edited['revision']})
    else:
        queued = workspace.export({**request, 'source': source, 'questions': questions})
    task = wait_task(workspace.jobs.get, queued)
    assert task['status'] == 'succeeded', task
    saved = task['result']['files']
    assert [f['status'] for f in saved] == ['success', 'success'], saved
    if not save_draft_first:
        assert workspace.open(request)['source'] == source
    for file, fields in zip(saved, questions):
        values = [fields[k] for k in ('year', 'paperType', 'paper', 'number', 'subject')]
        filename = '-'.join(values) + '.tex'
        path = Path(file['path'])
        assert path == chapters / fields['subject'].split('，')[0] / fields['year'] / filename
        header = r'\begin{problem}' + ''.join('{' + v + '}' for v in values)
        assert header in path.read_text(encoding='utf-8')
        row = question_index.get_row(path.relative_to(chapters).as_posix(), csv_path=index)
        assert [row[k] for k in ('年份', '试卷类型', '试卷名称', '原卷题号', '知识板块')] == values
        assert (row['标签'], row['题型']) == (fields['tags'], fields['kind'])


def test_draft_persists_multi_selection_proposal_apply_and_undo(workspace, monkeypatch):
    def compiled(source, *args, **kwargs):
        return {'ok': True, 'pdf': b'%PDF-1.4', 'log': 'mock compile'}

    def agent(prompt, schema, images):
        assert '第一处 2' in prompt and '第二处 3' in prompt
        return {'reply': '已更正数值。', 'edits': [
            {'selection': 1, 'before': '2', 'after': '25'},
            {'selection': 2, 'before': '3', 'after': '30'},
        ]}

    monkeypatch.setattr(desktop_workspace, 'compile_tex_preview', compiled)
    monkeypatch.setattr(desktop_revision, 'run_local_codex_json', agent)
    original = '🚀第一处 2；第二处 3。'
    document = workspace.create({'title': '选区', 'source': original})
    ident = document['id']
    left = {'id': 'left', 'start': 2, 'end': 7, 'label': '第一处'}
    right = {'id': 'right', 'start': 8, 'end': 13, 'label': '第二处'}
    saved = workspace.save({'id': ident, 'selections': [left, right], 'activeSelectionId': 'right'})
    assert saved['activeSelectionId'] == 'right'
    job = workspace.chat({'id': ident, 'prompt': '更正两个数值', 'scope': 'selection', 'selections': [left, right]})
    task = wait_task(workspace.jobs.get, job)
    assert task['status'] == 'succeeded', task.get('error')
    proposal = task['result']['proposals'][0]
    assert proposal['baseSource'] == original
    assert proposal['source'] == '🚀第一处 25；第二处 30。'
    assert len(proposal['changes']) == 2
    assert Path(proposal['beforePath']).exists() and Path(proposal['afterPath']).exists()

    another = desktop_workspace.DesktopWorkspace(workspace.library, workspace.state)
    try:
        assert another.resume({})['messages'][-1]['proposalId'] == proposal['id']
        changed = another.apply({'id': ident, 'proposalId': proposal['id']})
        assert changed['previewCurrent'] and changed['canUndo']
        assert changed['selections'][1]['end'] == right['end'] + 2
        assert Path(changed['sourcePath']).read_bytes().decode() == proposal['source']
        restored = another.undo({'id': ident})
        assert restored['source'] == original
        assert restored['selections'] == [left, right]
    finally:
        another.jobs.close()


@pytest.mark.parametrize('existing', [False, True])
def test_fill_solution_can_be_reviewed_and_adopted(workspace, monkeypatch, existing):
    source = r'\begin{problem}{2026}{M}{练习}{1}{运动学}求加速度。\end{problem}' if existing else '求加速度。'
    if existing:
        question = workspace.library / 'chapters' / '运动学' / '原题.tex'
        question.parent.mkdir()
        question.write_text(source, encoding='utf-8')
        document = workspace.create({'questionPath': '运动学/原题.tex'})
    else:
        document = workspace.create({'source': source})

    def fill(statement, **kwargs):
        assert statement == source
        assert kwargs['project_dir'] == workspace.library
        return statement + '\n\\begin{answer}$2$\\end{answer}\n\\begin{solutions}求导。\\end{solutions}'

    monkeypatch.setattr(desktop_workspace, 'fill_missing_solution', fill)
    monkeypatch.setattr(desktop_workspace, 'compile_tex_preview', lambda *args, **kwargs: {
        'ok': True, 'pdf': b'%PDF-1.4', 'log': 'mock compile',
    })
    request = {'id': document['id'], 'revision': document['revision']}
    task = wait_task(workspace.jobs.get, workspace.handlers['workspace.fill_solution'](request))
    assert task['status'] == 'succeeded', task.get('error')
    assert task['result']['source'] == source
    [proposal] = task['result']['proposals']
    assert proposal['baseSource'] == source
    assert task['result']['messages'][-1]['proposalId'] == proposal['id']
    adopted = workspace.apply({**request, 'proposalId': proposal['id']})
    assert adopted['source'] == proposal['source']
    assert adopted['previewCurrent']
    if existing:
        assert question.read_text(encoding='utf-8') == source


def test_fill_solution_disallows_a_stale_generation(workspace, monkeypatch):
    entered, release = Event(), Event()
    document = workspace.create({'source': '求加速度。'})
    request = {'id': document['id'], 'revision': document['revision']}

    def fill(statement, **kwargs):
        entered.set()
        assert release.wait(5)
        return statement

    monkeypatch.setattr(desktop_workspace, 'fill_missing_solution', fill)
    job = workspace.fill_solution(request)
    try:
        assert entered.wait(5)
        workspace.save({**request, 'source': '求速度。'})
    finally:
        release.set()
    task = wait_task(workspace.jobs.get, job)
    assert task['status'] == 'failed'
    assert '草稿已编辑' in task['error']
    assert workspace.open(request)['source'] == '求速度。'
    assert workspace.open(request)['proposals'] == []


def _batch_question(workspace, number, stem, complete=False):
    path = workspace.library / 'chapters' / '运动学' / f'2026-M-练习-{number}-运动学.tex'
    path.parent.mkdir(exist_ok=True)
    source = f'\\begin{{problem}}{{2026}}{{M}}{{练习}}{{{number}}}{{运动学}}{stem}\\end{{problem}}'
    if complete:
        source += r'\begin{answer}$2$\end{answer}\begin{solutions}根据速度公式。\end{solutions}'
    path.write_text(source, encoding='utf-8')
    return path.relative_to(workspace.library / 'chapters').as_posix(), path, source


def test_append_exam_questions_preserves_edits_images_and_student_version(workspace, monkeypatch):
    first, first_file, first_source = _batch_question(workspace, 1, '第一题。', complete=True)
    second, second_file, second_source = _batch_question(workspace, 2, '第二题。', complete=True)
    for path, source, color in ((first_file, first_source, 'blue'), (second_file, second_source, 'red')):
        directory = path.parent / path.stem
        directory.mkdir()
        Image.new('RGB', (12, 12), color).save(directory / '示意图.png')
        image = '\\includegraphics{' + path.stem + '/示意图.png}'
        source = source.replace(r'\end{problem}', image + r'\end{problem}')
        path.write_text(source, encoding='utf-8')

    assemble = desktop_library.create_library_handlers(workspace.library, workspace.state)['library.assemble']
    paper = workspace.create(assemble({'paths': [first.replace('/', '\\'), first], 'answers': False}))
    ident = paper['id']
    assert paper['exam'] == {'paths': [first], 'answers': False}
    edited = workspace.save({'id': ident, 'source': paper['source'].replace('第一题', '手动修改第一题')})
    monkeypatch.setattr(desktop_workspace, 'compile_tex_preview', lambda *args, **kwargs: {
        'ok': True, 'pdf': b'%PDF-1.4', 'log': 'mock compile',
    })
    assert wait_task(workspace.jobs.get, workspace.compile({'id': ident}))['status'] == 'succeeded'
    assert workspace.open({'id': ident})['previewCurrent']

    with pytest.raises(ValueError, match='新版本'):
        workspace.append_questions({'id': ident, 'paths': [second], 'revision': paper['revision']})
    appended = workspace.append_questions({'id': ident, 'paths': [first, second, second], 'revision': edited['revision']})
    assert appended['revision'] == edited['revision'] + 1
    assert appended['source'].startswith(edited['source'])
    assert appended['source'].count('第二题。') == 1
    assert r'\begin{answer}' not in appended['source'] and r'\begin{solutions}' not in appended['source']
    assert appended['exam'] == {'paths': [first, second], 'answers': False}
    assert not appended['previewCurrent']

    directory = Path(appended['sourcePath']).parent
    images = [directory / ref['path'] for ref in graphics_references(appended['source'])]
    assert images[0] != images[1]
    pixels = []
    for image in images:
        with Image.open(image) as loaded:
            pixels.append(loaded.getpixel((0, 0)))
    assert pixels == [(0, 0, 255), (255, 0, 0)]

    repeated = workspace.append_questions({'id': ident, 'paths': [second], 'revision': appended['revision']})
    assert repeated == workspace.open({'id': ident}) == appended


def test_append_exam_questions_inside_full_document_and_reject_other_drafts(workspace):
    first, _, _ = _batch_question(workspace, 1, '第一题。')
    second, _, _ = _batch_question(workspace, 2, '第二题。', complete=True)
    plain = workspace.create({'source': '普通草稿。'})
    with pytest.raises(ValueError, match='组卷工作稿'):
        workspace.append_questions({'id': plain['id'], 'paths': [second]})

    assemble = desktop_library.create_library_handlers(workspace.library, workspace.state)['library.assemble']
    paper = workspace.create(assemble({'paths': [first], 'answers': True}))
    prefix = '\\documentclass{UtopiaPhyCyclus_book}\n\\begin{document}\n' + paper['source']
    footer = '\\end{document}\n% 注释'
    source = prefix + '\n% \\end{document} 示例\n' + footer
    updated = workspace.save({'id': paper['id'], 'source': source})
    request = {'id': paper['id'], 'revision': updated['revision']}
    with pytest.raises(ValueError, match='无效'):
        workspace.append_questions({**request, 'paths': [second, '未收录.tex']})
    assert workspace.open(request) == updated
    appended = workspace.append_questions({**request, 'paths': [second]})
    assert appended['source'].startswith(prefix + '\n% \\end{document} 示例\n')
    assert appended['source'].endswith(footer)
    assert '第二题。' in appended['source'] and r'\begin{answer}' in appended['source']
    assert appended['source'].index('第二题。') < appended['source'].rindex(r'\end{document}')


def test_fill_solution_batch_preserves_order_and_reuses_pending_result(workspace, monkeypatch):
    okay, okay_path, original = _batch_question(workspace, 1, '速度是多少？')
    complete, _, _ = _batch_question(workspace, 2, '完整题。', complete=True)
    difficult, _, _ = _batch_question(workspace, 3, '缺条件。')
    active = workspace.create({'source': '当前工作稿。'})
    calls = []

    def fill(source, **kwargs):
        calls.append(source)
        if '缺条件' in source:
            raise ValueError('缺少长度数据')
        return source + r'\begin{answer}$2$\end{answer}\begin{solutions}根据速度公式。\end{solutions}'

    monkeypatch.setattr(desktop_workspace, 'fill_missing_solution', fill)
    monkeypatch.setattr(desktop_workspace, 'compile_tex_preview', lambda *args, **kwargs: {
        'ok': True, 'pdf': b'%PDF-1.4', 'log': 'mock compile',
    })
    request = {'questionPaths': [complete, difficult, okay, complete]}
    task = wait_task(workspace.jobs.get, workspace.handlers['workspace.fill_solution_batch'](request))
    assert task['status'] == 'succeeded'
    skipped, failed, ready = task['result']['items']
    assert [(item['questionPath'], item['status']) for item in (skipped, failed, ready)] == [
        (complete, 'skipped'), (difficult, 'failed'), (okay, 'ready'),
    ]
    assert failed['message'] == '缺少长度数据'
    assert len(calls) == 2 and '缺条件' in calls[0]
    assert workspace.resume({})['id'] == active['id']
    assert okay_path.read_text(encoding='utf-8') == original
    draft = workspace.open({'id': ready['documentId']})
    assert draft['questionPath'] == okay and draft['source'] == original
    assert draft['proposals'][0]['id'] == ready['proposalId']
    assert not any(item['title'].endswith('-2-运动学') for item in workspace.list({}))

    again = wait_task(workspace.jobs.get, workspace.fill_solution_batch({'questionPaths': [okay]}))
    assert again['result']['items'] == [ready]
    assert len(calls) == 2


def test_fill_solution_batch_cancellation_preserves_only_completed_items(workspace, monkeypatch):
    one, _, _ = _batch_question(workspace, 1, '第一题。')
    two, _, _ = _batch_question(workspace, 2, '第二题。')
    three, _, _ = _batch_question(workspace, 3, '第三题。')
    entered, release = Event(), Event()

    def fill(source, progress, **kwargs):
        progress('正在解题')
        if '第二题' in source:
            entered.set()
            assert release.wait(5)
        if '第三题' in source:
            pytest.fail('cancelled task started another question')
        return source + r'\begin{answer}$2$\end{answer}\begin{solutions}根据速度公式。\end{solutions}'

    monkeypatch.setattr(desktop_workspace, 'fill_missing_solution', fill)
    monkeypatch.setattr(desktop_workspace, 'compile_tex_preview', lambda *args, **kwargs: {
        'ok': True, 'pdf': b'%PDF-1.4', 'log': 'mock compile',
    })
    job = workspace.fill_solution_batch({'questionPaths': [one, two, three]})
    try:
        assert entered.wait(5)
        task = workspace.jobs.cancel(job)
        assert task['status'] == 'cancelled'
        assert task['progress']['completed'] == 1 and task['progress']['total'] == 3
        [ready] = task['progress']['items']
        assert ready['questionPath'] == one and ready['status'] == 'ready'
    finally:
        release.set()
    workspace.jobs.close()
    second = workspace.create({'questionPath': two})
    assert second['proposals'] == []
    assert not any(item['title'].endswith('-3-运动学') for item in workspace.list({}))


def test_fill_solution_batch_rejects_unsaved_draft_and_changed_original(workspace, monkeypatch):
    one, _, source = _batch_question(workspace, 1, '第一题。')
    two, changed_path, second = _batch_question(workspace, 2, '第二题。')
    draft = workspace.create({'questionPath': one})
    unsaved = source.replace('第一题', '用户编辑')
    workspace.save({'id': draft['id'], 'source': unsaved})

    def fill(source, **kwargs):
        assert source == second
        changed_path.write_text(second.replace('第二题', '题库新版'), encoding='utf-8')
        return source + r'\begin{answer}$2$\end{answer}\begin{solutions}根据速度公式。\end{solutions}'

    monkeypatch.setattr(desktop_workspace, 'fill_missing_solution', fill)
    monkeypatch.setattr(desktop_workspace, 'compile_tex_preview', lambda *args, **kwargs: {
        'ok': True, 'pdf': b'%PDF-1.4', 'log': 'mock compile',
    })
    task = wait_task(workspace.jobs.get, workspace.fill_solution_batch({'questionPaths': [one, two]}))
    assert task['status'] == 'succeeded'
    first, last = task['result']['items']
    assert first['status'] == last['status'] == 'failed'
    assert '待保存的工作稿' in first['message'] and '原题文件已有新版本' in last['message']
    assert workspace.open({'id': draft['id']})['source'] == unsaved


def test_open_original_reconstruct_and_keep_real_crop(workspace, tmp_path, monkeypatch):
    original = tmp_path / '原卷.pdf'
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((40, 70), 'Front cover')
        page = pdf.new_page()
        page.insert_text((40, 70), 'Question 7')
        page.draw_rect(pymupdf.Rect(100, 100, 160, 160), color=(0, 0, 0), fill=(0.8, 0.5, 0.3))
        pdf.save(original)

    def agent(prompt, schema, images):
        assert 'Question 7' in prompt and len(images) == 1
        return dict(status='ok', fragments=[dict(question_id='q1', number='7', kind='stem', latex='题图 [[FIG:f1]]')],
                    figures=[dict(id='f1', rect=[0.16, 0.115, 0.275, 0.20])])

    monkeypatch.setattr(pdf_import_service, 'run_local_codex_json', agent)
    created = workspace.create({'path': str(original)})
    assert created['pdfPageCount'] == 2
    assert 'inputKind' not in created
    assert workspace.create({'path': str(original)})['id'] == created['id']
    original.unlink()
    queued = workspace.reconstruct({'id': created['id'], 'pages': [2]})
    task = wait_task(workspace.jobs.get, queued)
    assert task['status'] == 'succeeded', task.get('error')
    imported = task['result']
    assert imported['originalPage'] == 2
    ref = graphics_references(imported['source'])[0]['path']
    crop = Path(imported['sourcePath']).parent / ref
    assert crop.read_bytes().startswith(b'\x89PNG\r\n\x1a\n')


@pytest.mark.parametrize(('provider', 'model', 'budget'), [
    ('workbuddy', 'hy4flash-free', 60),
    ('claude', None, 180),
    ('agy', 'gemini-pro-orchestrator-neon', 180),
])
def test_image_draft_persists_and_recognizes_editable_source(workspace, monkeypatch, provider, model, budget):
    from services.desktop_model import selected_model, selected_provider

    calls = []

    def agent(prompt, schema, images, *, timeout):
        calls.append(images)
        assert len(images) == 1 and images[0].startswith(b'\x89PNG\r\n\x1a\n')
        assert 'chemistry-image-to-latex' in prompt and '保留化学式的下标、离子电荷' in prompt
        assert len(prompt) < 1500
        assert timeout == budget and selected_provider() == provider and selected_model() == model
        with Image.open(BytesIO(images[0])) as submitted:
            assert submitted.size == (320, 240)
        return dict(status='ok', fragments=[dict(question_id='q1', number='1', kind='stem', latex='图片题 [[FIG:f1]]')],
                    figures=[dict(id='f1', rect=[0.25, 0.25, 0.75, 0.75])])

    monkeypatch.setattr(pdf_import_service, 'run_local_codex_json', agent)
    buffer = BytesIO()
    original_pixels = Image.new('RGB', (320, 240), 'white')
    original_pixels.paste((12, 90, 230), (90, 70, 130, 125))
    original_pixels.save(buffer, format='PNG')
    handlers = desktop_library.create_library_handlers(workspace.library, workspace.state)
    image = handlers['library.imageInput']({'data': base64.b64encode(buffer.getvalue()).decode(),
                                            'type': 'png', 'name': '截图.png'})
    created = workspace.create({'pdfPath': image['path'], 'inputKind': 'image', 'title': '截图'})
    ident = created['id']
    directory = Path(created['sourcePath']).parent
    metadata = directory / 'document.json'
    summary = directory / 'summary.json'
    assert json.loads(metadata.read_text(encoding='utf-8'))['inputKind'] == 'image'
    assert created['source'] == '' and calls == []

    # Drafts created by the old image entry only stored the upload path.
    for path in (metadata, summary):
        old = json.loads(path.read_text(encoding='utf-8'))
        old.pop('inputKind')
        path.write_text(json.dumps(old), encoding='utf-8')
    Path(image['path']).unlink()
    assert workspace.resume({})['inputKind'] == 'image'
    assert workspace.list({})[0]['inputKind'] == 'image'

    queued = workspace.reconstruct({'id': ident, 'firstPage': 1, 'lastPage': 1, 'agent': provider, 'model': model})
    task = wait_task(workspace.jobs.get, queued)
    assert task['status'] == 'succeeded', task.get('error')
    recognized = task['result']
    assert recognized['inputKind'] == 'image' and len(calls) == 1
    assert recognized['recognitionAgent'] == provider and recognized.get('recognitionModel') == model
    ref = graphics_references(recognized['source'])[0]['path']
    assert recognized['source'].index('图片题') < recognized['source'].index(ref)
    with Image.open(directory / ref) as crop:
        assert crop.size == (160, 120)
        assert crop.tobytes() == original_pixels.crop((80, 60, 240, 180)).tobytes()
    edited = workspace.save({'id': ident, 'source': recognized['source'].replace('图片题', '已修改')})
    assert '已修改' in edited['source']


def test_pdf_regions_reject_edits_outside_visible_text(workspace, monkeypatch):
    demo = workspace.state / 'demo'
    demo.mkdir()
    tex = demo / 'bank.tex'
    tex.write_text('Alpha 2 and keep 5\nBeta 3.', encoding='utf-8')
    preview = demo / 'visible.pdf'
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 70), 'Alpha 2 and keep 5')
        page.insert_text((40, 110), 'Beta 3.')
        regions = []
        for text in ('Alpha 2', 'Beta 3.'):
            hit = page.search_for(text)[0]
            hit.x0 -= 1
            hit.y0 -= 1
            hit.y1 += 1
            regions.append({'page': 1, 'rect': [hit.x0 / page.rect.width, hit.y0 / page.rect.height,
                                                 hit.x1 / page.rect.width, hit.y1 / page.rect.height]})
        pdf.save(preview)
    document = workspace.create({'path': str(tex), 'previewPath': str(preview)})

    def agent(prompt, schema, images):
        assert 'Alpha 2' in prompt and 'Beta 3.' in prompt and len(images) == 2
        return {'reply': '已修改。', 'edits': [{'selection': 1, 'before': '5', 'after': '6'}]}

    monkeypatch.setattr(desktop_revision, 'run_local_codex_json', agent)
    pending = workspace.chat({'id': document['id'], 'prompt': '改动两个选区', 'scope': 'selection', 'pdfSelections': regions})
    result = wait_task(workspace.jobs.get, pending)
    assert result['status'] == 'failed'
    assert '之外' in result['error']
    assert workspace.open({'id': document['id']})['source'] == document['source']


def test_cancel_running_tool_leaves_draft_source_unchanged(workspace, monkeypatch, tmp_path):
    started = tmp_path / 'child-running'

    def agent(*args):
        script = 'from pathlib import Path; import sys, time; Path(sys.argv[1]).touch(); time.sleep(60)'
        run([sys.executable, '-c', script, str(started)], timeout=70, capture_output=True)
        pytest.fail('cancelled tool should never complete')

    monkeypatch.setattr(desktop_revision, 'run_local_codex_json', agent)
    document = workspace.create({'source': 'Existing source.'})
    queued = workspace.chat({'id': document['id'], 'prompt': '等待模型'})
    for _ in range(60):
        if started.exists():
            break
        time.sleep(0.025)
    assert started.exists()
    before_cancel = time.monotonic()
    assert workspace.jobs.cancel({'id': queued['taskId']})['status'] == 'cancelled'
    workspace.jobs.close()
    assert time.monotonic() - before_cancel < 8
    resumed = workspace.resume({})
    assert resumed['source'] == document['source']
    assert [message['role'] for message in resumed['messages']] == ['user']


def test_rpc_adds_only_to_connected_bank(tmp_path):
    bank = tmp_path / 'bank'
    (bank / 'chapters').mkdir(parents=True)
    state = tmp_path / 'state'
    command = [sys.executable, '-u', str(Path(__file__).resolve().parents[1] / 'services/desktop_rpc.py'),
               '--library', str(bank), '--state-dir', str(state)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8') as child:
        def call(method, params=None):
            request = {'id': 9, 'method': method, 'params': params or {}}
            child.stdin.write(json.dumps(request, ensure_ascii=False) + '\n')
            child.stdin.flush()
            reply = json.loads(child.stdout.readline())
            assert reply.get('id') == 9 and 'error' not in reply, reply
            return reply['result']

        try:
            assert Path(call('system.ping')['library']) == bank
            assert call('library.summary')['total'] == 0
            header = r'\begin{problem}{2024}{M}{原卷}{3}{离子反应，物质的量}'
            source = header + '\n' + r'滴定管中盛有标准溶液，怎样判断滴定终点？\end{problem}'
            document = call('workspace.create', {'title': '隔离题库样题', 'source': source})
            queued = call('workspace.export', {'id': document['id'], 'chapter': '酸碱中和滴定',
                                               'title': '测试卷', 'year': '2026', 'tags': ['桌面测试']})
            result = wait_task(lambda params: call('task.get', params), queued)
            assert result['status'] == 'succeeded', result
            saved = result['result']['files'][0]
            assert saved['status'] == 'success', saved
            path = Path(saved['path'])
            written = path.read_text(encoding='utf-8')
            assert path.is_relative_to(bank / 'chapters') and '桌面测试' in written
            assert r'\begin{problem}{2026}{M}{测试卷}{3}{酸碱中和滴定，物质的量}' in written
            assert path.parent.parent.name == '酸碱中和滴定'
            [row] = call('library.search', {'groupModules': True, 'module': '酸碱中和滴定', 'query': '物质的量'})['rows']
            assert row['subject'] == '酸碱中和滴定，物质的量' and row['type'] == '实验题'
            assert call('library.summary')['total'] == 1
            assert call('workspace.resume')['source'] == source
            original = Path(document['sourcePath'])
            assert original.is_relative_to(state) and original.is_file()
        finally:
            child.stdin.close()
            assert child.wait(timeout=10) == 0


@pytest.mark.skipif(shutil.which('xelatex') is None, reason='needs XeLaTeX')
def test_real_preview_and_export_pdf(workspace, tmp_path):
    document = workspace.create({'source': r'\begin{problem}{2026}{M}{编译}{1}{电场}电场强度为 $E=2\,\mathrm{N/C}$。\end{problem}'})
    ident = document['id']
    queued = workspace.compile({'id': ident})
    for _ in range(600):
        task = workspace.jobs.get({'id': queued['taskId']})
        if task['status'] not in ('queued', 'running'):
            break
        time.sleep(0.1)
    assert task['status'] == 'succeeded', (task.get('error'), task.get('log', '')[-2000:])
    assert workspace.open({'id': ident})['previewCurrent']
    destination = tmp_path / '预览.pdf'
    transfer = wait_task(workspace.jobs.get, workspace.export_pdf({'id': ident, 'path': str(destination)}))
    assert transfer['status'] == 'succeeded'
    with pymupdf.open(destination) as pdf:
        assert pdf.page_count == 1
        assert '电场强度' in pdf[0].get_text()
