"""Resolve instrument references inside an OCR job without enabling tools in the CLI."""
from functools import lru_cache
import json
from pathlib import Path
import re


_PLUGIN = Path(__file__).parent / "agent_skills/plugins/utopia_lab_tikz"
_NAMES = {"physics": "物理", "math": "数学", "chemistry": "化学"}
_LOOKUP = re.compile(r"\[\[LAB_LOOKUP:([^\[\]\n]{1,1200})\]\]")
_PIC = re.compile(r"\{\s*lab/([a-z0-9-]+)\s*\}")
_PRESET = re.compile(r"(?:\\UtopiaMeter(?:\s*\[[^\]]*\])?\s*\{|/utopia lab/preset\s*=\s*\{?)([a-z0-9-]+)")
_PAIRED = re.compile(r"\[\[INSTRUMENT(?::(?:diagram|photo|unreproducible))?\]\]"
                     r"(?P<crop>\s*(?:\[\[FIG:[^\]\n]+\]\]|\\UtopiaImageCrop(?:\s*\[[^\]\n]*\])?\s*\{[^{}]+\}\s*\{[^{}]+\}))"
                     r"(?P<drawing>.*?)\[\[/INSTRUMENT\]\]", re.S)


@lru_cache(maxsize=1)
def subject():
    key = json.loads((_PLUGIN / "manifest.json").read_text(encoding="utf-8-sig"))["ocr_subject"]
    if key not in _NAMES:
        raise ValueError("本项目的识别工具包学科无效。")
    return key


@lru_cache(maxsize=1)
def bundle():
    # This is the only drawing catalogue the recognition job can request.
    # The full portable TeX library remains available to the document renderer.
    data = json.loads((_PLUGIN / "assets/catalog/ocr.json").read_text(encoding="utf-8-sig"))
    if data["subject"] != subject():
        raise ValueError("识别目录与当前题库学科不一致，请重新同步本项目的仪器工具包。")
    return data


def dispatch_hint():
    name = _NAMES[subject()]
    return (f"【{name}仪器调度·UtopiaLabTikZ/{subject()}】逐幅辨认题干、选项、答案和解析。"
            "遇到仪器仪表或组合装置，使用本库资料按原图绘制。尚缺资料时先返回 [[LAB_LOOKUP:器材名、量程格数或操作名]]；"
            "纯文本只返回标记，分页 JSON 放入唯一 stem 的 latex，答案 JSON 放入 answer_tex。"
            "整机多用电表先核对 multimeter-front 的面板，局部表盘按原图量程与分度。电阻箱区分固定标尖与转动指针。独立器材图只留本体、刻度及铭牌。"
            "后台提供资料后再交完整原格式。无仪器直接转录。")


def _terms(text):
    return " ".join(text.casefold().replace("μ", "µ").replace("×", "x").split())


def _matches(label, text):
    key = _terms(label)
    if not key:
        return False
    if label.isascii():
        return bool(re.search(r"(?<![a-z0-9-])" + re.escape(key) + r"(?![a-z0-9-])", text))
    return key in text


def _match_rows(rows, text):
    selected = []
    for row in rows:
        size = max((len(s) for s in (row["name"], row["id"], *row["aliases"]) if _matches(s, text)), default=0)
        if size:
            selected.append((size, row))
    return [row for _, row in sorted(selected, key=lambda pair: -pair[0])]


def _meters(data, instruments, text):
    candidates = []
    for row in data["meters"]:
        if _matches(row["id"], text):
            candidates.append((100, row))
            continue
        if row["instrument"] not in instruments:
            continue
        score = 0
        maximum = row["maximum"]
        if isinstance(maximum, (float, int)):
            unit = _terms(row["unit"])
            suffixes = {unit, {"a":"安","v":"伏","ma":"毫安","mv":"毫伏","µa":"微安"}.get(unit, unit)}
            if any(re.search(r"(?<![.\d])" + re.escape(f"{maximum:g}") + r"\s*" + re.escape(suffix), text)
                   for suffix in suffixes):
                score += 8
        if row["divisions"] and re.search(r"(?<!\d)" + str(row["divisions"]) + r"\s*(?:格|等分)", text):
            score += 4
        if row["multiplier"] and re.search(r"x\s*" + str(row["multiplier"]) + r"(?!\d)", text):
            score += 10
        if row["evidence"] in ("exam-verified-grid", "manufacturer-verified-grid"):
            score += 1
        candidates.append((score, row))
    return [r for _, r in sorted(candidates, key=lambda pair: -pair[0])[:6]]


def reference(text, *, requested=False):
    """Authoritative examples, keys and anchors for this page, all from the current bank."""
    data = bundle()
    needle = _terms(text)
    parts = _match_rows(data["instruments"], needle)
    if not parts and "电表" in needle:
        parts = [r for r in data["instruments"] if r["id"] in {"ammeter", "voltmeter", "multimeter"}]
    # A mention of a flask is enough to match a part, but not a whole transfer procedure.
    recipes = [r for r in data["assemblies"] if any(_matches(word, needle) for word in
               (r["id"], r["name"], *(a for a in r["aliases"] if a not in {"容量瓶", "分液漏斗", "布氏漏斗"})))]
    meters = _meters(data, {r["id"] for r in parts}, needle)
    ids = {r["instrument"] for r in meters} | {part for r in recipes for part in r["components"]}
    known = {r["id"] for r in parts}
    parts.extend(row for row in data["instruments"] if row["id"] in ids - known)
    if not requested and not (parts or recipes or meters):
        return ""
    lines = [f"【本题仪器资料·{_NAMES[subject()]}】已从本项目 utopia-lab-tikz 技能取回。"
             "依照原图选用以下图元或组合；示例的读数、液面、端子、量程和位置按题图替换。"
             "将候选放入原裁图协议规定的 tikzpicture 中。使用本题库已有 ID，信息不足按原图回退。"]
    for row in parts:
        keys = "、".join(row["parameters"]) or "无"
        lines.append(f"{row['name']} | 参数 {keys} | 锚点 {','.join(row['anchors'])} | {row['example']}")
        if row.get("usage"):
            lines.append(row["usage"])
    for row in meters:
        scale = f"{row['minimum']}…{row['maximum']} {row['unit']}" if row['maximum'] is not None else row['unit']
        grid = f"，{row['divisions']} 格" if row['divisions'] else "，按原图核对非均匀刻度"
        step = f"，每格 {row['division_value']}" if row['division_value'] is not None else ""
        factor = f"，倍率 ×{row['multiplier']}" if row['multiplier'] else ""
        labels = "、".join(row["label_text"])
        center = f"，中值 {row['ohm_center']} Ω" if row["ohm_center"] is not None else ""
        lines.append(f"{row['id']} | {row['mode']} {scale}{grid}{step}{factor}{center}，标数 {labels} | "
                     + r"\pic[/utopia lab/preset=" + row['id'] + r"] (m) {lab/" + row['instrument'] + "};")
    for row in recipes:
        lines.append(f"{row['name']} | {row['description']}\n{row['example']}")
    if not parts and not recipes and not meters:
        lines.append("当前题库可用图元：" + "、".join(f"{r['name']}={r['id']}" for r in data["instruments"]))
        lines.append("没有可信匹配时按原图用基础 TikZ；关键细节无法复刻时采用原始裁图。")
    return "\n".join(lines)


@lru_cache(maxsize=1)
def _allowed():
    return ({r["id"] for r in bundle()["instruments"]}, {r["id"] for r in bundle()["meters"]})


def _foreign(text):
    referenced_parts = set(_PIC.findall(text))
    referenced_meters = set(_PRESET.findall(text))
    if not (referenced_parts or referenced_meters):
        return set()
    parts, meters = _allowed()
    return (referenced_parts - parts) | (referenced_meters - meters)


def _request(text, have_reference):
    names = _LOOKUP.findall(text)
    if names:
        return "、".join(names)
    if "[[LAB_LOOKUP" in text:
        raise ValueError("后台返回的仪器检索标记不完整，请重试。")
    if _foreign(text) or (not have_reference and ("[[INSTRUMENT" in text or _PIC.search(text) or _PRESET.search(text))):
        return text
    # A transcription can preserve the caption while dropping the drawing.
    figure_cues = ("[[FIG:", r"\UtopiaImageCrop", r"\begin{tikzpicture}", "如图", "下图", "图中", "见图", "图示")
    if not have_reference:
        caption = any(cue in text for cue in figure_cues) or re.search(r"\b(?:fig(?:ure)?\.?|diagram|shown below)\b", text, re.I)
        if caption and reference(text):
            return text
    return ""


def _finish(latex):
    if "[[LAB_LOOKUP" in latex:
        raise ValueError("后台收到本题库仪器资料后仍返回检索标记，请重试识别。")
    if _foreign(latex):
        def fallback(m):
            if _foreign(m["drawing"]):
                return "[[INSTRUMENT:unreproducible]]" + m["crop"] + "[[/INSTRUMENT]]"
            return m[0]
        latex = _PAIRED.sub(fallback, latex)
        if _foreign(latex):
            raise ValueError("识别稿引用了当前题库未提供的仪器图元，且没有对应的原始裁图。")
    return latex


def _page_bodies(response):
    fragments = response.get("fragments") if isinstance(response, dict) else None
    if not isinstance(fragments, list):
        return []
    return [f for f in fragments if isinstance(f, dict) and isinstance(f.get("latex"), str)]


def route_page(prompt, recognize, native_text=""):
    context = reference(native_text) if native_text.strip() else ""
    result = recognize(prompt + ("\n\n" + context if context else ""))
    query = _request("\n".join(f["latex"] for f in _page_bodies(result)), bool(context))
    if query:
        material = reference(native_text + "\n" + query, requested=True)
        result = recognize(prompt + "\n\n" + material)
    for f in _page_bodies(result):
        f["latex"] = _finish(f["latex"])
    return result


def _solution_fields(raw):
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.I))
    except (ValueError, TypeError):
        return None
    return data if isinstance(data, dict) else None


def route_messages(messages, recognize, *, solution=False):
    # Preserve the image-bearing turns and keep the resolved context through
    # any later crop-localization retry. Only the OCR operation calls here.
    have_reference = any(isinstance(m.get("content"), str) and
                         m["content"].startswith("【本题仪器资料·") for m in messages)
    reply = recognize(messages)
    values = _solution_fields(reply) if solution else None
    text = reply
    if values is not None:
        text = "\n".join(v for k, v in values.items() if k in ("answer_tex", "solutions_tex") and isinstance(v, str))
    query = _request(text, have_reference)
    if query:
        messages.append({"role": "user", "content": reference(query, requested=True)})
        reply = recognize(messages)
        values = _solution_fields(reply) if solution else None
    if values is not None:
        fixed = dict(values)
        for key in ("answer_tex", "solutions_tex"):
            if isinstance(fixed.get(key), str):
                fixed[key] = _finish(fixed[key])
        return json.dumps(fixed, ensure_ascii=False) if fixed != values else reply
    return _finish(reply)
