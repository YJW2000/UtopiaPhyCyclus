"""Local, deterministic chemistry search across question text and metadata."""
import datetime
import math
import re
import unicodedata
from dataclasses import dataclass


# Related terms expand recall; literal matches get the largest match factor.
RELATED_TERMS = (
    ("酸碱中和滴定", "酸碱滴定", "中和滴定", "滴定终点", "滴定管"),
    ("氧化还原反应", "氧化数", "化合价升降", "电子转移"),
    ("离子反应", "离子方程式", "离子共存"),
    ("物质的量", "摩尔质量", "阿伏加德罗常数"),
    ("化学反应热", "反应焓变", "热化学方程式"),
    ("化学反应速率与平衡", "平衡常数", "平衡移动", "勒夏特列原理"),
    ("电离平衡", "电离常数", "弱电解质"),
    ("盐类水解", "水解平衡", "水解常数"),
    ("沉淀溶解平衡", "溶度积", "沉淀转化"),
    ("原电池", "化学电源", "电极反应"),
    ("电解池", "电解", "电镀"),
    ("化学键", "离子键", "共价键"),
    ("物质分类", "混合物", "纯净物"),
    ("烃和烃的衍生物", "官能团", "同分异构体"),
    ("生物大分子与合成高分子", "聚合反应", "缩聚", "加聚"),
    ("图像法", "图象法", "图像分析", "图象分析"),
    ("控制变量", "控制变量法", "实验探究"),
)
FIELD_WEIGHTS = {
    "题干": 5.0, "标签": 6.0, "知识点": 6.0, "物理方法": 6.0,
    "知识板块": 4.0, "解析": 3.0, "答案": 2.0, "备注": 2.0,
    "题型": 2.0, "试卷名称": 2.0, "文件名称": 1.0, "年份": 1.0,
}
SORT_OPTIONS = ("相关度", "录入时间：由新到旧", "录入时间：由旧到新", "难度：由低到高", "难度：由高到低")
QUERY_WORDS = ("溶液", "试剂", "酸碱", "浓度", "滴定", "溶质", "溶剂", "烧杯", "电极", "电子", "导管", "沉淀")


def normalize(text):
    return "".join(re.findall(r"[\w]+", unicodedata.normalize("NFKC", str(text or "")).casefold()))


def _plain_text(text):
    # Remove LaTeX control words but keep their argument text and formulas.
    text = re.sub(r"(?m)(?<!\\)%.*$", "", str(text or ""))
    text = re.sub(r"\\(?:begin|end)\{[^}]*\}|\\[a-zA-Z]+\*?", " ", text)
    return normalize(text)


def _grams(text):
    return frozenset(text[i:i + 2] for i in range(len(text) - 1))


_RELATED = {}
for _group in RELATED_TERMS:
    _normalized_group = {normalize(term) for term in _group}
    for _term in _normalized_group:
        _RELATED.setdefault(_term, set()).update(_normalized_group - {_term})


@dataclass(frozen=True)
class SearchDocument:
    row: dict
    fields: tuple


def build_documents(rows):
    return tuple(SearchDocument(dict(row), tuple(
        (field, _plain_text(row.get(field, "")), weight)
        for field, weight in FIELD_WEIGHTS.items() if row.get(field)
    )) for row in rows)


def metadata_terms(row):
    return {normalize(term) for field in ("知识点", "物理方法", "标签", "知识板块")
            for term in re.split(r"[\s,，、;；/|]+", str(row.get(field, "") or ""))
            if len(normalize(term)) >= 2}


def _query_terms(query, documents=(), vocabulary=None):
    vocabulary = set(vocabulary or ()) | {normalize(term) for group in RELATED_TERMS for term in group} | set(QUERY_WORDS)
    for doc in documents:
        vocabulary.update(metadata_terms(doc.row))
    ordered = sorted(vocabulary, key=lambda word: (-len(word), word))
    terms = []
    # Common natural-language wrappers carry no subject information.
    query = re.sub(r"帮我(?:找一下|查找|找|查)|有关|相关题目|相关的题目|的题目|题目|关于", " ", query)
    def add_fragment(fragment):
        terms.extend(term for term in re.split(r"以及|并且|和|与|的", fragment) if term)

    for part in re.split(r"[\s,，、;；/|]+", query):
        part = normalize(part)
        while part:
            found = next(((i, word) for i in range(len(part))
                          for word in ordered if part.startswith(word, i)), None)
            if found is None:
                add_fragment(part)
                break
            offset, word = found
            if offset:
                add_fragment(part[:offset])
            terms.append(word)
            part = part[offset + len(word):]
    terms = list(dict.fromkeys(term for term in terms if term))
    if len(terms) > 1:
        stop_words = {"在", "上", "下", "中", "时", "是", "有", "用", "求", "请", "找", "查", "一下"}
        terms = [term for term in terms if term not in stop_words]
    return tuple(terms)


def _term_match(term, fields):
    related = _RELATED.get(term, ())
    grams = _grams(term) if len(term) >= 3 else ()
    best, reason = 0.0, ""
    for field, value, weight in fields:
        strength, kind = 0.0, ""
        if term in value:
            strength, kind = 1.0, "命中"
        elif any(word in value for word in related):
            strength, kind = 0.55, "关联"
        elif len(term) >= 3:
            overlap = sum(gram in value for gram in grams)
            coverage = overlap / len(grams)
            if overlap >= 2 and coverage >= 0.6:
                strength, kind = 0.4 * coverage, "近似"
        score = weight * strength
        if score > best:
            best, reason = score, f"{field}{kind}「{term}」"
    return best, reason


def search(documents, query, *, terms=None):
    """Return all matching rows; sorting and pagination never truncate recall."""
    query = str(query or "").strip()
    if not query or not normalize(query):
        return []
    terms = _query_terms(query, documents) if terms is None else terms
    if not terms:
        return []
    results = []
    phrase = normalize(query)
    for doc in documents:
        matches = [_term_match(term, doc.fields) for term in terms]
        matched = [(score, reason) for score, reason in matches if score > 0]
        if not matched:
            continue
        coverage = len(matched) / len(terms)
        # Complete phrases and covering more query terms lead the ranking.
        phrase_bonus = 6.0 if any(phrase in value for _, value, _ in doc.fields) else 0.0
        score = sum(value for value, _ in matched) * (0.5 + coverage) + phrase_bonus
        results.append({"row": doc.row, "score": score,
                        "reason": "；".join(reason for _, reason in matched)})
    return sort_results(results)


def _entry_time(row):
    try:
        return datetime.datetime.fromisoformat(str(row.get("初次录入的时间", "")).strip()).timestamp()
    except (ValueError, TypeError, OSError, OverflowError):
        return None


def _difficulty(row):
    try:
        value = float(row.get("难度星级", ""))
        return value if math.isfinite(value) and 0 <= value <= 6 else None
    except (TypeError, ValueError):
        return None


def sort_results(results, order="相关度"):
    def key(result):
        row = result["row"]
        tie = (-result["score"], str(row.get("相对文件路径", "")), str(row.get("题目ID", "")))
        if order.startswith("录入时间"):
            value = _entry_time(row)
            direction = -1 if order == "录入时间：由新到旧" else 1
        elif order.startswith("难度"):
            value = _difficulty(row)
            direction = -1 if order == "难度：由高到低" else 1
        else:
            return tie
        return (value is None, direction * value if value is not None else 0, *tie)
    return sorted(results, key=key)
