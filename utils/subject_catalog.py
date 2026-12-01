"""Mathematics modules from JinLingxi/MathCyclus, utils/core_config.py at ea520622."""
import re


SUBJECTS = [
    "集合", "复数", "不等式", "函数", "概率", "统计", "排列组合", "解析几何", "圆锥曲线",
    "解三角形", "三角函数", "立体几何", "向量", "数列", "导数", "线性规划", "数论",
    "命题与逻辑", "流程框图", "未分类",
]

# These are the two distinct geometry modules in the upstream OCR taxonomy.
SUBJECT_GUIDANCE = (
    "解析几何用于点、直线、圆；椭圆、双曲线和抛物线归入圆锥曲线。"
    "涉及多个板块时，主板块在前，用中文逗号分隔；无法确定时用未分类。"
)


def normalize_subjects(value, allowed=SUBJECTS, *, strict=False):
    """Keep valid modules in supplied order, using the first for filing."""
    names = [name.strip() for name in re.split("[,，;；、]", value or "") if name.strip()]
    if strict:
        for name in names:
            if name not in allowed:
                raise ValueError(f"“{name}”不属于题库知识板块，请从候选板块中选择。")
    valid = dict.fromkeys(name for name in names if name in allowed and name != "未分类")
    return "，".join(valid) or "未分类"


def subjects_in_text(text):
    # Match 三角函数 as a whole before looking for a separate occurrence of 函数.
    names = sorted((s for s in SUBJECTS if s != "未分类"), key=len, reverse=True)
    return list(dict.fromkeys(re.findall("|".join(map(re.escape, names)), text)))
