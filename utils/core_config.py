import os
from dotenv import load_dotenv

# ================= 配置与常量 =================
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Only read this application's configuration, never a parent directory's .env.
load_dotenv(os.path.join(BASE_DIR, ".env"))
_library = os.getenv('UTOPIA_DESKTOP_LIBRARY') or BASE_DIR
CHAPTERS_DIR = os.path.join(_library, "chapters")
CSV_INDEX_PATH = os.path.join(_library, "utils", "题库索引表.csv")

# 读取 OCR 提示词 (优先从文件读取，否则从环境变量)
ocr_prompt_file = os.path.join(BASE_DIR, "ocr_prompt.txt")
if os.path.exists(ocr_prompt_file):
    with open(ocr_prompt_file, "r", encoding="utf-8") as f:
        AI_OCR_PROMPT = f.read()
else:
    # 处理 .env 中的换行符转义
    AI_OCR_PROMPT = os.getenv(
        "AI_OCR_PROMPT",
        "请识别图片中的高中化学题，并严格按照 LaTeX 格式输出；多道题必须分别输出完整结构，禁止合并。",
    ).replace('\\n', '\n')


SUBJECTS = [
    "物质分类", "离子反应", "氧化还原反应", "钠及其化合物", "氯及其化合物",
    "物质的量", "铁及其化合物", "金属材料", "原子结构与元素周期律", "元素周期表与元素周期律",
    "化学键", "硫及其化合物", "氮及其化合物", "无机非金属材料", "化学反应热",
    "化学反应速率与平衡", "电离平衡", "盐类水解", "沉淀溶解平衡", "酸碱中和滴定",
    "原电池", "电解池", "原子结构（选修部分）", "分子结构（选修部分）", "晶体结构与性质",
    "烃和烃的衍生物", "生物大分子与合成高分子", "未分类",
]

PAPER_TYPES = {"G": "高考题", "M": "模拟题", "W": "外国题", "XK": "学考题", "XS": "线上联考", "QJ": "强基计划题", "JS": "竞赛题", "WK": "挖空题"}
