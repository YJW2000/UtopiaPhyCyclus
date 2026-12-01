import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest
from services.fuzzy_search_service import build_documents, search, sort_results
from utils import question_index


class FuzzySearchTests(unittest.TestCase):
    def test_exact_search_ignores_old_vector_settings_and_uses_local_index(self):
        with tempfile.TemporaryDirectory() as folder:
            csv_path = Path(folder, "utils", "题库索引表.csv")
            for name in ("matching", "other"):
                Path(folder, name + ".tex").write_text("test", encoding="utf-8")
            question_index.replace_rows([
                {"题目ID": "1", "文件名称": "matching", "相对文件路径": "matching.tex", "题干": "单调区间"},
                {"题目ID": "2", "文件名称": "other", "相对文件路径": "other.tex", "解析": "单调区间"},
            ], csv_path=csv_path)
            script = '''
from pathlib import Path
from unittest.mock import patch
import streamlit as st
import utopia_phycyclus_app as app

old_settings = {
    "AI_EMBEDDING_BASE_URL": "http://127.0.0.1:1",
    "AI_EMBEDDING_API_KEY": "fixture",
    "AI_EMBEDDING_MODEL_NAME": "fixture",
}

def show_result(title, content, path, *args, **kwargs):
    st.write("result:" + Path(path).name)

with (
    patch("utils.core_config.CSV_INDEX_PATH", __CSV_PATH__),
    patch.object(app, "CHAPTERS_DIR", __CHAPTERS_PATH__),
    patch.object(app, "_read_library_environment", return_value=old_settings),
    patch.object(app, "load_question_editor_assets", return_value={"content": "test"}),
    patch.object(app, "render_browse_question_editor_card", side_effect=show_result),
):
    app.page_advanced_search()
'''.replace("__CSV_PATH__", repr(str(csv_path))).replace("__CHAPTERS_PATH__", repr(folder))
            app_test = AppTest.from_string(script, default_timeout=40)
            app_test.session_state["adv_search_mode"] = "语义搜索"
            app_test.session_state["adv_semantic_query"] = "旧查询"
            app_test.session_state["adv_search_active"] = True
            app_test.run()

            self.assertFalse(app_test.exception)
            self.assertFalse(any(radio.key == "adv_search_mode" for radio in app_test.radio))
            self.assertFalse(any(widget.key == "adv_semantic_query" for widget in app_test.text_input))
            self.assertFalse(any("result:" in item.value for item in app_test.markdown))

            app_test.selectbox(key="adv_t1").set_value("题目内容").run()
            app_test.text_input(key="adv_q1").set_value("单调区间").run()

            self.assertFalse(app_test.exception)
            self.assertEqual([item.value for item in app_test.markdown if item.value.startswith("result:")],
                             ["result:matching.tex"])

    def test_each_text_and_metadata_field_is_searchable(self):
        for field in ("题干", "标签", "知识点", "物理方法", "知识板块", "解析", "答案", "备注", "试卷名称"):
            with self.subTest(field=field):
                rows = [{field: r"\textbf{自定义关联术语}", "题目ID": "1"}, {"题干": "无关内容"}]
                self.assertEqual([hit["row"]["题目ID"] for hit in search(build_documents(rows), "自定义关联术语")], ["1"])

    def test_alias_partial_typo_and_chinese_compound_queries(self):
        docs = build_documents([
            {"题目ID": "force", "知识点": "韦达定理"},
            {"题目ID": "impact", "物理方法": "等差数列的通项公式", "标签": "公差"},
            {"题目ID": "split", "物理方法": "空间向量的坐标运算"},
            {"题目ID": "other", "题干": "随机抽样"},
        ])
        for query in ("根与系数的关系", "韦达定", "韦达定里", "帮我查找关于根与系数的关系的题目"):
            self.assertEqual(search(docs, query)[0]["row"]["题目ID"], "force")
        self.assertEqual(search(docs, "等差数列公差")[0]["row"]["题目ID"], "impact")
        self.assertEqual(search(docs, "空间向量的坐标运算")[0]["row"]["题目ID"], "split")
        for query in ("", "  ", "！？", "没有任何匹配的关键词"):
            self.assertEqual(search(docs, query), [])
        docs = build_documents([{"题干": "上方有一盏灯"}, {"题干": "直线与曲线交于两点"}])
        self.assertEqual(len(search(docs, "直线与曲线")), 1)

    def test_multi_field_coverage_and_literal_matches_rank_first(self):
        docs = build_documents([
            {"题目ID": "related", "标签": "等差中项"},
            {"题目ID": "literal", "标签": "公差"},
            {"题目ID": "both", "题干": "已知一个公差", "物理方法": "数学归纳法"},
        ])
        hits = search(docs, "公差 数学归纳法")
        self.assertEqual([hit["row"]["题目ID"] for hit in hits], ["both", "literal", "related"])
        self.assertIn("物理方法", hits[0]["reason"])

    def test_all_sorts_unknown_values_last_and_stable_ties(self):
        rows = [
            {"题目ID": "old", "初次录入的时间": "2025-01-01 12:00:00", "难度星级": "1.5"},
            {"题目ID": "new", "初次录入的时间": "2026-01-01 12:00:00", "难度星级": "5"},
            {"题目ID": "unknown", "初次录入的时间": "bad", "难度星级": "NaN"},
        ]
        hits = [{"row": row, "score": i} for i, row in enumerate(rows)]
        for order, expected in (
            ("相关度", ["unknown", "new", "old"]),
            ("录入时间：由新到旧", ["new", "old", "unknown"]),
            ("录入时间：由旧到新", ["old", "new", "unknown"]),
            ("难度：由高到低", ["new", "old", "unknown"]),
            ("难度：由低到高", ["old", "new", "unknown"]),
        ):
            self.assertEqual([h["row"]["题目ID"] for h in sort_results(hits, order)], expected)
        self.assertEqual([h["row"]["题目ID"] for h in hits], ["old", "new", "unknown"])

    def test_page_search_sort_paging_edit_refresh_and_empty_query(self):
        with tempfile.TemporaryDirectory() as folder:
            for i in range(23):
                Path(folder, f"{i}.tex").write_text("test", encoding="utf-8")
            script = '''
import os
import streamlit as st
from unittest.mock import patch
from services.fuzzy_search_service import build_documents, search
import utopia_phycyclus_app as app
folder = FOLDER
route = st.radio('Test route', ['search', 'other'])
version = st.radio('Index version', [1, 2])
rows = [{'题目ID': str(i), '题干': '公差', '物理方法': '等差数列',
         '文件名称': str(i), '相对文件路径': f'{i}.tex',
         '初次录入的时间': f'2026-01-{i+1:02d} 12:00:00', '难度星级': str(i % 6)}
        for i in range(23 if version == 1 else 2)]
def show(label, content, path, *args, **kwargs):
    st.write('result:' + os.path.basename(path))
if route == 'search':
    with patch.object(app, 'CHAPTERS_DIR', folder), patch.object(app, '_csv_index_cache_token', return_value=(folder, version)), patch.object(app.question_index, 'fuzzy_search', side_effect=lambda query: search(build_documents(rows), query)), patch.object(app, 'load_question_editor_assets', return_value={'content': 'test'}), patch.object(app, 'render_browse_question_editor_card', side_effect=show):
        app.page_fuzzy_search()
'''.replace("FOLDER", repr(folder))
            script_path = Path(folder, "fuzzy_test_app.py")
            script_path.write_text(script, encoding="utf-8")
            at = AppTest.from_file(str(script_path), default_timeout=40).run()
            self.assertFalse(at.exception, str(at.exception))
            at.text_input(key="fuzzy_query").set_value("公差").run()
            self.assertFalse(at.exception)
            self.assertIn("查找结果 · 23 题", [h.value for h in at.subheader])
            at.radio(key="fuzzy_sort_order").set_value("录入时间：由新到旧").run()
            self.assertIn("result:22.tex", [m.value for m in at.markdown])
            at.number_input(key="fuzzy_results_page").set_value(3).run()
            self.assertEqual(len([m for m in at.markdown if m.value.startswith("result:")]), 3)
            at.radio(key="fuzzy_sort_order").set_value("难度：由低到高").run()
            self.assertEqual(at.session_state["fuzzy_results_page"], 1)
            at.number_input(key="fuzzy_results_page").set_value(3).run()
            at.radio[1].set_value(2).run()
            self.assertFalse(at.exception)
            self.assertIn("查找结果 · 2 题", [h.value for h in at.subheader])
            self.assertEqual(at.session_state["fuzzy_results_page"], 1)
            at.radio[0].set_value("other").run()
            at.radio[0].set_value("search").run()
            self.assertEqual(at.text_input(key="fuzzy_query").value, "公差")
            Path(folder, "1.tex").unlink()
            at.run()
            self.assertIn("查找结果 · 2 题", [h.value for h in at.subheader])
            self.assertTrue(any("题目文件不存在" in warning.value for warning in at.warning))
            at.text_input(key="fuzzy_query").set_value("   ").run()
            self.assertFalse(at.exception)
            self.assertFalse(at.subheader)


if __name__ == "__main__":
    unittest.main()
