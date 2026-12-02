"""Embed the definitions actually used by a drawing so exported TeX travels with it."""
from functools import lru_cache
import json
from pathlib import Path
import re

ASSETS = Path(__file__).resolve().parents[1] / "services/agent_skills/plugins/utopia_lab_tikz/assets"
PICTURE = re.compile(r"\\begin\{tikzpicture\}(?P<body>.*?)\\end\{tikzpicture\}", re.DOTALL)
TYPE = re.compile(r"(?<![A-Za-z0-9/])lab/([a-z0-9-]+)\b")

METER = re.compile(r"\\UtopiaMeter(?:\s*\[[^\]]*\])?\s*\{([a-z0-9-]+)\}")
STAMP = "% UtopiaLabTikZ definitions "


@lru_cache(maxsize=1)
def catalog():
    return json.loads((ASSETS / "catalog/instruments.json").read_text(encoding="utf-8-sig"))


@lru_cache(maxsize=1)
def meter_scales():
    return json.loads((ASSETS / "catalog/meter-scales.json").read_text(encoding="utf-8-sig"))


@lru_cache(maxsize=1)
def chemical_assemblies():
    return json.loads((ASSETS / "catalog/chem-assemblies.json").read_text(encoding="utf-8-sig"))


def find_meter_scales(text, instruments):
    compact = text.casefold().replace(" ", "").replace("μ", "µ")
    units = {"v": "伏", "mv": "毫伏", "a": "安", "ma": "毫安", "µa": "微安"}
    digits = re.search(r"(\d+)\s*(?:格|等分)", text)
    ranked = []
    for row in meter_scales():
        kind = row["instrument"]
        if kind not in instruments and row["id"] not in compact:
            continue
        unit = str(row["unit"]).casefold().replace("μ", "µ")
        number = row.get("maximum")
        score = 100 if row["id"] in compact else 0
        if isinstance(number, (float, int)) and unit:
            spellings = (unit, units.get(unit, unit))
            # A terminal 3 V must never match the trailing digits of 13 V.
            matched = any(re.search(r"(?<![.\d])" + re.escape(f"{number:g}{suffix}"), compact)
                          for suffix in spellings)
            score += 12 * matched
        if digits:
            score += 5 * (row.get("divisions") == int(digits[1]))
        if row.get("evidence") == "exam-verified-grid":
            score += 1
        ranked.append((score, row))
    return [row for _, row in sorted(ranked, key=lambda pair: -pair[0])[:6]]


@lru_cache(maxsize=1)
def ocr_instrument_hint():
    pairs = "、".join(f"{item['name']}={item['id']}" for item in catalog())
    return ("【可编辑仪器】如原图有下列器材，在仪器候选 tikzpicture 中可使用 "
            + r"\pic (a) {lab/图元ID};。题意相关的读数、视角和端子按原图设置；"
            + "原题电表须核对量程、格数和每格代表的值；同量程允许有不同分度。不绘制原题未示的端子。"
            + "标准图元可与手绘路径组合。图元目录：" + pairs)


@lru_cache(maxsize=1)
def _definitions():
    folder = ASSETS / "tex"
    include = re.compile(r"\\(?:input|InputIfFileExists)\{(utopia-[a-z0-9-]+\.tex)\}(?:\{\}\{\})?")
    roots = include.findall((folder / "utopialabtikz.sty").read_text(encoding="utf-8-sig"))
    seen = set()

    def expand(name):
        if name in seen:
            return ""
        seen.add(name)
        text = (folder / name).read_text(encoding="utf-8-sig")
        return include.sub(lambda match: expand(match[1]), text)

    library = "\n".join(expand(name) for name in roots)
    # Work with complete top-level \tikzset statements. A file may declare six
    # gauges in one statement, and their keys and helper macros can live in a
    # different module. Preserve the package's actual inclusion order.
    library = re.sub(r"(?m)^\s*%[^\n]*\n", "\n", library)
    common, shapes, cursor = [], {}, 0
    for match in re.finditer(r"\\tikzset\s*\{", library):
        if match.start() < cursor:
            continue
        depth = 1
        for token in re.finditer(r"(?<!\\)%[^\n]*|\\[{}%]|[{}]", library[match.end():]):
            if token[0] == "{":
                depth += 1
            elif token[0] == "}":
                depth -= 1
                if depth == 0:
                    break
        else:
            raise ValueError("仪器库中的 TikZ 定义未闭合。")
        end = match.end() + token.end()
        statement = library[match.start():end]
        names = re.findall(r"pics/lab/([a-z0-9-]+)/\.style\s*=", statement)
        if names:
            common.append(library[cursor:match.start()])
            for name in names:
                shapes[name] = statement
            cursor = end
    common.append(library[cursor:])
    # TikZ picture options reject TeX paragraph tokens, including empty lines.
    def compact_lines(code):
        return "\n".join(line for line in code.splitlines() if line.strip())
    return compact_lines("\n".join(common)), {name: compact_lines(code) for name, code in shapes.items()}


def embed_lab_definitions(source):
    if "lab/" not in source and r"\UtopiaMeter" not in source:
        return source

    def embed(match):
        body = match["body"]
        if STAMP in body:
            return match[0]
        content = re.sub(r"(?m)(?<!\\)%[^\n]*", "", body)
        used = set(TYPE.findall(content))
        wanted = set(METER.findall(content))
        if wanted:
            used.update(row["instrument"] for row in meter_scales() if row["id"] in wanted)
        if not used:
            return match[0]
        core, available = _definitions()
        used.intersection_update(available)
        if not used:
            return match[0]
        pending = list(used)
        while pending:
            item = pending.pop()
            dependencies = set(TYPE.findall(available[item])) & available.keys() - used
            pending.extend(dependencies)
            used.update(dependencies)
        names = sorted(used)
        definitions = "\n".join([STAMP + ", ".join(names), core, *dict.fromkeys(available[name] for name in names)])
        # Keep the environment intact for the question bank's TikZ extractor.
        # Root-level options are applied to the drawing after the local keys exist.
        start = re.match(r"\s*\[", body)
        if start:
            depth = 1
            braces = 0
            end = start.end()
            while end < len(body) and depth:
                char = body[end]
                if char == "{":
                    braces += 1
                elif char == "}":
                    braces -= 1
                elif braces == 0 and char in "[]":
                    depth += 1 if char == "[" else -1
                end += 1
            if depth:
                return match[0]
            options = body[:end].strip()
            # TikZ executes the first scope's options during picture initialization.
            # Pure TeX definitions in this key run before the author's options.
            return (r"\begin{tikzpicture}[/utils/exec={" + "\n" + definitions
                    + "\n}," + options[1:-1] + "]" + body[end:] + r"\end{tikzpicture}")
        return r"\begin{tikzpicture}" + "\n" + definitions + "\n" + body + r"\end{tikzpicture}"

    return PICTURE.sub(embed, source)


def compact_lab_definitions(source):
    """Accept only a byte-for-byte copy of the definitions shipped by this library."""
    if STAMP not in source:
        return source
    core, available = _definitions()

    def compact(match):
        body = match["body"]
        marker = re.search(re.escape(STAMP) + r"([a-z0-9, -]+)\n", body)
        if not marker:
            return match[0]
        names = marker[1].split(", ")
        if any(name not in available for name in names):
            return match[0]
        payload = "\n".join([STAMP + ", ".join(names), core, *dict.fromkeys(available[name] for name in names)])
        option_prefix = "[/utils/exec={\n" + payload + "\n},"
        plain_prefix = "\n" + payload + "\n"
        if body.startswith(option_prefix):
            restored_body = "[" + body[len(option_prefix):]
        elif body.startswith(plain_prefix):
            restored_body = body[len(plain_prefix):]
        else:
            return match[0]
        candidate = r"\begin{tikzpicture}" + restored_body + r"\end{tikzpicture}"
        return candidate if embed_lab_definitions(candidate) == match[0] else match[0]

    return PICTURE.sub(compact, source)
