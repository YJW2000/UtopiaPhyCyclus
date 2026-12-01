"""Canonical math question types shared by editors and the derived index."""
import re

QUESTION_TYPES = ("单项选择题", "多项选择题", "填空题", "解答题")


def require_question_type(value):
    if value not in QUESTION_TYPES:
        raise ValueError("请为每道题选择题型：" + "、".join(QUESTION_TYPES) + "。")
    return value


def infer_question_type(content, subject=""):
    """Suggest a type from explicit labels, option layout and answer evidence.

    Manual canonical metadata wins. Reassess unsupported old types from the
    stem so imported questions and the derived index use the same vocabulary.
    """
    from utils.latex_ops import parse_meta_data

    meta, clean = parse_meta_data(content)
    old_type = meta.get("题型", "")
    if old_type in QUESTION_TYPES:
        return old_type
    if old_type in ("单选", "单选题"):
        return "单项选择题"
    if old_type in ("多选", "多选题", "不定项选择题"):
        return "多项选择题"
    # Ignore drawings and comments: their coordinate names are not options.
    text = re.sub(r"\\begin\{tikzpicture\}[\s\S]*?\\end\{tikzpicture\}", "", clean)
    text = re.sub(r"(?m)^\s*%.*$", "", text)
    stem = re.split(r"\\begin\{(?:answer|solutions?)\}|\\textbf\{解析[：:]?\}", text)[0]
    has_choices = bool(
        re.search(r"\\begin\{choices\}|\\choice\b", stem)
        or re.search(r"\\begin\{enumerate\}\[[^\]]*\\Alph", stem)
        or (re.search(r"(?:^|\n)\s*A[.．、]", stem) and re.search(r"(?:^|\n)\s*D[.．、]", stem))
    )
    hints = str(meta.get("标签", "")) + " " + stem
    if old_type == "选择题" or has_choices or re.search(r"单项选择|多项选择|单选|多选|不定项选择", hints):
        if re.search(r"多项选择|多选|不定项|多个选项|两项或", hints):
            return QUESTION_TYPES[1]
        if re.search(r"单项选择|单选|只有一[项个]", hints):
            return QUESTION_TYPES[0]
        answer_match = re.search(r"\\begin\{answer\}([\s\S]*?)\\end\{answer\}", text)
        answer = answer_match.group(1) if answer_match else ""
        # Contiguous BC/ACD, or separated A、C, in the answer environment.
        compact_answer = re.sub(r"\\[A-Za-z]+|[{}$\s、，,和及]", "", answer)
        groups = re.findall(r"(?<![A-Za-z])[A-D]{1,4}(?![A-Za-z])", compact_answer)
        # Some imported files keep the answer inside the problem's explanation.
        if not groups:
            groups = re.findall(r"(?:答案|故选|选项为)[：:\s]*[${\\\s]*(?:text\{|boxed\{|textbf\{)*\s*([A-D]{1,4})(?![A-Za-z])", text)
        if any(len(set(group)) > 1 for group in groups):
            return QUESTION_TYPES[1]
        return QUESTION_TYPES[0]
    if "填空题" in hints or re.search(
        r"\\fillin\b|\\underline\s*\{\s*(?:\\(?:hspace\*?|q?quad|enspace|phantom)\b|\s*\})|_{3,}|＿{2,}", stem
    ):
        return "填空题"
    return "解答题"


def normalize_legacy_type(source):
    """When saving an edited question, replace an unsupported stored type."""
    from utils.latex_ops import inject_meta_data, parse_meta_data

    meta, body = parse_meta_data(source)
    if not meta.get("题型") or meta["题型"] in QUESTION_TYPES:
        return source
    meta["题型"] = infer_question_type(source)
    return inject_meta_data(body, meta)
