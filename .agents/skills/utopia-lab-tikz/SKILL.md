---
name: utopia-lab-tikz
description: 为高中物理题识图与 PDF 录题选用本题库的 TikZ 仪器图元，根据原图核对重绘。
---

本项目是物理题库。识图录题和 PDF 识别读取 `services/agent_skills/plugins/utopia_lab_tikz/assets/catalog/ocr.json` 中的图元、参数、锚点与示例。该目录的学科须与同一插件 `manifest.json` 的 `ocr_subject=physics` 一致。

后台任务会在识别提示词中提供检索标记的用法。扫描图可先请求所需仪器，随后按返回的本题资料及原图转录。PDF 有文字层时可直接取得匹配的资料。把图插回所属题干、选项、答案或解析的位置；按原图核对读数、位置和可辨认的细节。项目保留原始裁图，编辑器可切换原图和重绘图。

手工出图及编译说明见 `services/agent_skills/plugins/utopia_lab_tikz/SKILL.md`。
