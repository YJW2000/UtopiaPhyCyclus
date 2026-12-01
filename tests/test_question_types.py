import unittest
import runpy
import tempfile
from pathlib import Path
from unittest.mock import patch
from services.question_type_service import QUESTION_TYPES, infer_question_type, require_question_type
from utils.latex_ops import inject_meta_data
from utils.csv_ops import _parse_tex_content


class QuestionTypeTests(unittest.TestCase):
    def test_choice_answers_in_common_formats(self):
        for answer, expected in [(r'$A$', '单项选择题'), ('BD', '多项选择题'),
                                 (r'\boxed{\text{答案：ACD}}', '多项选择题'),
                                 (r'\textbf{A、C}', '多项选择题')]:
            with self.subTest(answer=answer):
                content = r'\begin{problem}实验情景\begin{choices}\choice{甲}\choice{乙}\end{choices}\end{problem}'
                content += r'\begin{answer}' + answer + r'\end{answer}'
                self.assertEqual(infer_question_type(content, '电学实验'), expected)

    def test_enumerated_options_and_embedded_answer(self):
        content = r'\begin{problem}波形图\begin{enumerate}[label=\Alph*.]\item 甲\item 乙\end{enumerate}\textbf{解析：}\boxed{\text{答案：BC}}\end{problem}'
        self.assertEqual(infer_question_type(content), '多项选择题')

    def test_math_stems_and_legacy_types(self):
        self.assertEqual(QUESTION_TYPES, ('单项选择题', '多项选择题', '填空题', '解答题'))
        for body, expected in [
            (r'随机试验中事件发生的概率为\underline{\hspace{4em}}。', '填空题'),
            (r'求此多项式的所有实根，并说明理由。', '解答题'),
            (r'若 $a+b=6$，则 $b+a=$ \fillin{}。', '填空题'),
            (r'证明数列 $\underline{a_n}$ 有界。', '解答题'),
        ]:
            for old_type in ('实验题', '计算题'):
                source = inject_meta_data(r'\begin{problem}' + body + r'\end{problem}', {'题型': old_type})
                self.assertEqual(infer_question_type(source), expected)

    def test_manual_type_survives_content_edit_and_index_parse(self):
        content = inject_meta_data(r'\begin{problem}新题干\end{problem}', {'题型': '填空题'})
        self.assertEqual(_parse_tex_content(content, '模拟卷')[1], '填空题')

    def test_missing_type_blocks_creation_before_any_write(self):
        from services.question_service import create_question_file
        with patch('services.question_service.os.path.exists', return_value=False), patch('services.question_service.atomic_write_text') as write:
            with self.assertRaisesRegex(ValueError, '选择题型'):
                create_question_file('new.tex', r'\begin{problem}题干\end{problem}', '2026', 'M', '卷', '1', '电场')
            write.assert_not_called()
        for value in (None, '', '选择题', '实验题', '计算题'):
            with self.assertRaises(ValueError):
                require_question_type(value)

    def test_mixed_paper_preserves_order_and_does_not_assign_points_by_position(self):
        from utopia_phycyclus_app import _exam_document_parts, _write_exam_bundle

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            blocks = []
            for index in range(1, 13):
                path = root / f'q{index}.tex'
                stem = r'求 $a_n$。' if index < 12 else r'\begin{choices}[2]\choice{{$A$}}\choice{{$B$}}\end{choices}'
                path.write_text(r'\begin{problem}{2026}{M}{练习}{' + str(index) + r'}{数列}' + stem
                                + r'\end{problem}\begin{answer}ANSWER\end{answer}', encoding='utf-8')
                blocks.append({'type': 'question', 'path': str(path)})
            pre, body, post, sources = _exam_document_parts('数学练习', blocks, '试卷类模板')
            self.assertEqual(body.count(r'\begin{question}'), 12)
            self.assertIn(r'\begin{choices}\item $A$\item $B$\end{choices}', body)
            self.assertNotIn('points', body)
            self.assertNotIn('实验题', pre + body + post)
            outputs = _write_exam_bundle('数学练习', str(root), pre, body, post, sources, '试卷类模板')
            self.assertNotIn('ANSWER', Path(outputs['题目']).read_text(encoding='utf-8'))
            self.assertEqual(Path(outputs['题目（含答案）']).read_text(encoding='utf-8').count('ANSWER'), 12)

    def test_legacy_csv_and_existing_index_agree_in_desktop_filters_and_statistics(self):
        import csv
        from services.desktop_library import create_library_handlers
        from utils import question_index

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / 'utils' / '题库索引表.csv'
            legacy.parent.mkdir()
            with legacy.open('w', encoding='utf-8-sig', newline='') as output:
                writer = csv.writer(output)
                writer.writerow(['题目ID', '文件名称', '相对文件路径', '题型', '试卷类型', '题干', '答案'])
                writer.writerow(['1', '概率', '概率.tex', '实验题', 'M', r'事件的概率为\underline{\quad}。', '0.5'])
                writer.writerow(['2', '集合', '集合.tex', '选择题', 'M', '选出正确的命题。', 'AD'])
            original = legacy.read_bytes()
            library = create_library_handlers(root, root / 'state')
            expected = {'填空题': 1, '多项选择题': 1}
            self.assertEqual(library['library.summary']({})['types'], expected)
            # Reopen a pre-migration SQLite index without rebuilding from TeX.
            with question_index.connection(legacy) as db, db:
                db.execute('UPDATE questions SET "题型"=? WHERE "题目ID"=?', ('实验题', '1'))
            with patch.object(question_index, '_ready', set()):
                self.assertEqual(library['library.statistics']({})['type_counts'], expected)
                self.assertEqual(library['library.search']({'type': '填空题'})['total'], 1)
                self.assertEqual(library['library.search']({'type': '实验题'})['total'], 0)
            self.assertEqual(legacy.read_bytes(), original)

    def test_rebuilding_index_keeps_manual_type_and_id(self):
        import utils.core_config as config
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chapters = root / 'chapters'
            chapters.mkdir()
            filename = '2026-M-卷-1-函数.tex'
            content = inject_meta_data(r'\begin{problem}{2026}{M}{卷}{1}{函数}修改后题干\end{problem}', {'ID': '42', '题型': '填空题'})
            (chapters / filename).write_text(content, encoding='utf-8')
            index = root / 'index.csv'
            with patch.object(config, 'CHAPTERS_DIR', str(chapters)), patch.object(config, 'CSV_INDEX_PATH', str(index)):
                runpy.run_path('utils/init_sqlite_index.py', run_name='__main__')
                runpy.run_path('utils/init_sqlite_index.py', run_name='__main__')
            from utils.question_index import read_rows
            rows = read_rows(csv_path=str(index))
            self.assertFalse(index.exists(), 'SQLite rebuild must not recreate the old CSV')
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['题目ID'], '42')
            self.assertEqual(rows[0]['题型'], '填空题')


if __name__ == '__main__':
    unittest.main()
