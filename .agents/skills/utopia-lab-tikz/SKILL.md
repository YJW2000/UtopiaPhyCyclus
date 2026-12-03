---
name: utopia-lab-tikz
description: 为高中化学题识图与 PDF 录题选用本题库的 TikZ 仪器图元，根据原图核对重绘。
---

本项目是化学题库。识图录题和 PDF 识别读取 `services/agent_skills/plugins/utopia_lab_tikz/assets/catalog/ocr.json` 中的图元、参数、锚点与示例。该目录的学科须与同一插件 `manifest.json` 的 `ocr_subject=chemistry` 一致。

后台任务会在识别提示词中提供检索标记的用法。扫描图可先请求所需仪器，随后按返回的本题资料及原图转录。PDF 有文字层时可直接取得匹配的资料。把图插回所属题干、选项、答案或解析的位置；按原图核对读数、位置和可辨认的细节。项目保留原始裁图，编辑器可切换原图和重绘图。

遇到线条交叠、文字遮挡或扫描模糊时，在编辑器的“题图预览”中切换“原图”和“清晰化预览”。遮挡处只描出卷面可辨认的边界，看不清的刻度、端点或标注记为“无法辨认”。第一轮对照原卷同一题号和分图，核对数量、朝向、刻度、连线及标注落点。第二轮将编译结果按实际卷面尺寸与原裁图叠合，复查遮挡前后关系和小字可读性。像素核验始终读取原图，供放大阅读的清晰化 PNG 可另行导出。

手工出图及编译说明见 `services/agent_skills/plugins/utopia_lab_tikz/SKILL.md`。

使用本库的 chemistry-reference-profiles 图谱辨别冷凝管、漏斗、洗气瓶等器皿。按实际器口确定气路、水路与分层位置。原卷变体查 chemistry-instrument-review 中的题号、选项、核对记录及缩印说明。
