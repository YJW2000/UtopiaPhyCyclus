"""Select catalogue examples for the instruments in the current drawing."""
from contextvars import ContextVar
from services.agent_skills.base_skill import BaseDiagramSkill
from utils.lab_tikz import catalog, chemical_assemblies, find_meter_scales

_selected = ContextVar("lab_tikz_matched", default=())
_scales = ContextVar("lab_tikz_matched_scales", default=())
_assemblies = ContextVar("lab_tikz_matched_assemblies", default=())


class LabTikzSkill(BaseDiagramSkill):
    skill_id = "utopia-lab-tikz"
    name = "数理化生实验仪器绘图"
    description = "按题图的刻度、读数、接口及视角调用原生 TikZ 仪器图元。"

    def match_intent(self, user_instruction, question_context):
        text = f"{user_instruction} {question_context}".casefold()
        matches = [item for item in catalog()
                   if any(name.casefold() in text for name in [item["id"], item["name"], *item["aliases"]])]
        _selected.set(tuple(matches[:5]))
        _scales.set(tuple(find_meter_scales(text, {row["id"] for row in matches})))
        recipes = []
        for recipe in chemical_assemblies():
            words = [recipe["name"], recipe["id"], *recipe["aliases"]]
            weight = max((len(w) for w in words if w in text and w not in ("容量瓶", "分液漏斗", "布氏漏斗")), default=0)
            if weight:
                recipes.append((weight, recipe))
        _assemblies.set(tuple(s for _, s in sorted(recipes, key=lambda pair: -pair[0])[:2]))
        if matches or _scales.get() or _assemblies.get():
            return True, .99
        return ("仪器" in text or "实验装置" in text, .80)

    def get_system_instructions(self):
        base = ("为题图选择下列仪器，用具名 pic 的锚点连接；只调整题目指定的读数、液面、接线与视角。"
                "按原图保留错误选项。自动排版使用可复刻线稿的 TikZ；实物图或无法可靠复刻的图使用原图。"
                "先数刻线间隔并确认端子、标数与指针。题图的对应关系需用原图核对。")
        entries = []
        for item in _selected.get():
            keys = ", ".join(item.get("parameters", []))
            anchors = ", ".join(item.get("anchors", []))
            entries.append(f"{item['name']} lab/{item['id']}；/utopia lab/ 参数 {keys}；锚点 {anchors}")
        for row in _scales.get():
            entries.append(f"{row['id']}　{row['minimum']}…{row['maximum']} {row['unit']}，{row['divisions']} 格；"
                           f"每格 {row['division_value']}，证据 {row['evidence']}。{row['example']}")
        for recipe in _assemblies.get():
            entries.append(recipe["name"] + "。" + recipe["description"] + " 可编辑组合示例：\n" + recipe["example"])
        return "\n".join([base, *entries])

    def get_canonical_snippets(self):
        examples = [dict(name=s["name"], description=s["description"], code=s["example"]) for s in _assemblies.get()]
        examples.extend(dict(name=row["id"], description="已命名的量程及分度", code=(r"\begin{tikzpicture}" + "\n" + row["example"] + "\n" + r"\end{tikzpicture}")) for row in _scales.get())
        return examples + [dict(name=item["name"], description="参数置于 pic 自身的可选参数中",
                     code=(r"\begin{tikzpicture}" + "\n" + r"\pic (instrument) {lab/"
                           + item["id"] + "};\n" + r"\end{tikzpicture}"))
                for item in _selected.get()]
