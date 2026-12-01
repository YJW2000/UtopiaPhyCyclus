"""Upstream mathematics catalog, OCR intake and filing of multi-module questions."""
from pathlib import Path

import pymupdf
import pytest

from services import desktop_workspace, pdf_import_service, question_import_ai_service
from services.ai_batch_import import draft_question
from services.desktop_library import create_library_handlers
from services.tex_import_service import parse_tex_questions
from utils import csv_ops, question_index
from utils.core_config import SUBJECTS
from utils.subject_catalog import subjects_in_text


EXPECTED = ("集合 复数 不等式 函数 概率 统计 排列组合 解析几何 圆锥曲线 解三角形 三角函数 立体几何 "
            "向量 数列 导数 线性规划 数论 命题与逻辑 流程框图 未分类").split()


def test_upstream_modules_and_classification(monkeypatch):
    assert SUBJECTS == EXPECTED
    assert subjects_in_text("三角函数与数列，再与函数概念对照") == ["三角函数", "数列", "函数"]
    response = {"subjects": ["电场", "三角函数", "未分类", "数列", "三角函数"]}
    monkeypatch.setattr(question_import_ai_service, "_request_json", lambda *a: response)
    assert question_import_ai_service.classify_question("题干", SUBJECTS, {})["subject"] == "三角函数，数列"
    response["subjects"] = ["磁场运动", "../外部"]
    with pytest.raises(ValueError, match="有效知识板块"):
        question_import_ai_service.classify_question("题干", SUBJECTS, {})


def test_raw_tex_and_batch_agree_on_subject_order_and_fallback():
    defaults = dict(year="2026", paper_type="M", paper="数学卷", number="1", subject="未分类")
    source = r"\begin{problem}{2026}{M}{数学卷}{1}{概率,未知,排列组合,概率}例题\end{problem}"
    draft = draft_question({"content": source, "filename": "题.tex"}, defaults)
    assert draft.subject == "概率，排列组合" and "{概率，排列组合}" in draft.content
    assert draft.filename.endswith("-概率，排列组合.tex")
    source = source.replace("概率,未知,排列组合,概率", "电学实验")
    question, = parse_tex_questions(source, "原题.tex", defaults, allowed_subjects=SUBJECTS)
    assert question.subject == "未分类" and "{未分类}" in question.content


@pytest.mark.parametrize("image_input", [False, True])
def test_pdf_or_image_fragments_reach_math_files_and_index(monkeypatch, tmp_path, image_input):
    bank, state = tmp_path / "bank", tmp_path / "state"
    chapters = bank / "chapters"
    chapters.mkdir(parents=True)
    csv = bank / "utils" / "题库索引表.csv"
    monkeypatch.setattr(desktop_workspace, "CHAPTERS_DIR", str(chapters))
    monkeypatch.setattr(csv_ops, "CHAPTERS_DIR", str(chapters))
    monkeypatch.setattr(csv_ops, "CSV_INDEX_PATH", str(csv))
    monkeypatch.setattr("services.question_service.record_operation", lambda *a, **kw: None)
    fragments = [
        dict(question_id="q1", number="1", kind="stem", latex="求曲线的切线斜率。", subjects=["导数", "解析几何"]),
        dict(question_id="q1", number="1", kind="stem", latex="再求切点。", subjects=["解析几何", "导数"]),
        dict(question_id="q1", number="1", kind="answer", latex="答案略", subjects=["统计"]),
        dict(question_id="q2", number="2", kind="stem", latex="列出包含元素的集合。", subjects=["伪分类"]),
    ]

    def agent(prompt, schema, *args, **kwargs):
        assert "圆锥曲线" in prompt and "subjects" in prompt
        assert schema["properties"]["fragments"]["items"]["properties"]["subjects"]["items"]["enum"] == EXPECTED
        return dict(status="ok", fragments=fragments, figures=[])

    monkeypatch.setattr(pdf_import_service, "run_local_codex_json", agent)
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((50, 60), "Questions")
        source = pdf_import_service.import_pdf(pdf.tobytes(), resource_dir=tmp_path / "assets", image_input=image_input,
                                               defaults={"subject": "集合", "year": "2026", "paper": "课程练习"})
    workspace = desktop_workspace.DesktopWorkspace(bank, state)
    try:
        document = workspace.create({"title": "练习", "source": source})
        questions = parse_tex_questions(source, "原卷.tex", {}, allowed_subjects=SUBJECTS)
        files = workspace._export_questions(document, questions, "", [], {})["files"]
    finally:
        workspace.jobs.close()
    assert [f["status"] for f in files] == ["success", "success"]
    for file, expected in zip(files, ["导数，解析几何", "集合"]):
        path = Path(file["path"])
        assert path.relative_to(chapters).parts[0] == expected.split("，")[0]
        assert ("{" + expected + "}") in path.read_text(encoding="utf-8")
        indexed = question_index.get_row(path.relative_to(chapters).as_posix(), csv_path=csv)
        assert indexed["知识板块"] == expected
    handlers = create_library_handlers(bank, state)
    assert [m["name"] for m in handlers["library.summary"]({})["modules"]] == EXPECTED
    assert handlers["library.search"]({"browseMode": "module", "module": "导数"})["total"] == 1
