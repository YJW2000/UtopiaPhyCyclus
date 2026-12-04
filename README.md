# 乌托邦高中物理题库助手（UtopiaPhyCyclus）

面向高中物理教师的本地题库。可以从截图、试卷 PDF 或已有 LaTeX 录入题目，按知识板块、年份和题型查找，再把同一组选题排成学生练习和教师解析。发行包提供空题库和模板，首次使用可以从一道自己的题或桌面版演示题开始。

另外两科也提供独立的 Windows、macOS 和 iPad 下载。[数学题库 1.2.2](https://github.com/YJW2000/UtopiaPhyCyclus/releases/tag/math-v1.2.2) · [化学题库 1.2.2](https://github.com/YJW2000/UtopiaPhyCyclus/releases/tag/chemistry-v1.2.2)

## 下载与安装

物理版 **1.2.2** 对应 Git 分支 `main`。按设备选择下表中的一个包，文件校验值见 [物理版 1.2.2 发行页](https://github.com/YJW2000/UtopiaPhyCyclus/releases/tag/physics-v1.2.2)。

| 使用方式 | 下载 | 首次启动 |
| --- | --- | --- |
| Windows x64 桌面版，适合边看 PDF 边改题 | [桌面安装器](https://github.com/YJW2000/UtopiaPhyCyclus/releases/download/physics-v1.2.2/UtopiaPhyCyclus-Desktop-Preview-1.2.2-windows-x64.exe) | 安装器内置 Python 与题库所需的 TeX 运行环境。已有题库可在「设置 → 本地题库」选择**题库根目录**（打开后能看到 `chapters/`）。 |
| Windows 经典版，在浏览器中操作 | [Windows ZIP](https://github.com/YJW2000/UtopiaPhyCyclus/releases/download/physics-v1.2.2/Utopia-physics-1.2.2-windows.zip) | 完整解压到可写目录，双击 `Start-Windows.cmd`。 |
| macOS 经典版，在浏览器中操作 | [macOS ZIP](https://github.com/YJW2000/UtopiaPhyCyclus/releases/download/physics-v1.2.2/Utopia-physics-1.2.2-macos.zip) | 完整解压到可写目录，双击 `Start-Mac.command`，也可在解压目录运行 `sh Start-Mac.command`。 |
| iPad 原生版，可离线录题和组卷 | [iPad ZIP](https://github.com/YJW2000/UtopiaPhyCyclus/releases/download/physics-v1.2.2/Utopia-physics-1.2.2-ipad.zip) | 用「文件」解压，在 Apple 的 **Swift Playground** 中打开 `Utopia-physics.swiftpm` 并运行。 |

Windows 和 macOS 经典 ZIP 首次启动时联网准备 Python 和依赖，已安装的 64 位 CPython 3.10–3.12 会被复用。随后会打开本机浏览器。需要中文 PDF、TikZ 或 AI 识题时，用能执行终端命令的 Agent 打开题库目录，对它说一句话：**请按题库里的《跨平台发布》为这台电脑配置题库、中文 PDF 和 AI 识题，并实际验证。** 旧版 Windows 完整便携包另有内置运行环境及启动说明。[跨平台安装与迁移](docs/跨平台发布.md) · [旧版便携包说明](docs/发行与安装.md)

## 从一道题到一份试卷

### Windows 桌面版

1. **打开一道题。** 在「TeX 录入」点「打开演示题」，或选自己的 `.tex` 文件。修改源码后点「编译 PDF」，对照预览检查公式、单位和插图。这条路径可以直接体验，无需配置 AI。
2. **保存到题库。** 点「另存入库」，核对年份、试卷名称、原卷题号和知识板块，再确认保存。未入库的编辑进度可从「最近文稿」继续。以后修改已入库的题，用「保存原题」。
3. **查回并选题。** 在「题目查找」输入刚才保存的卷名，或在「全局浏览」按板块、题型、年份筛选。记不清原文时可切换「模糊查找」，例如输入“牛二”。打开结果核对 PDF，点「加入试题篮」。
4. **导出学生卷和教师版。** 在「组卷排版」调整题序并填写卷名。学生卷取消勾选「包含答案与解析」，点「生成试卷并打开工作台」，从「更多操作」导出 PDF 或 LaTeX。要另出教师版，勾选该项后点「生成新试卷」，即可带上题库中已有的答案与解析。分享含图的 `.tex` 时，一并复制同名的「相关图」目录。

**从截图或原卷开始**时，在「设置 → 模型连接」选择已登录且支持图片输入的本机 Agent 和模型。粘贴截图或在「图片识别」选择图片会自动开始识别。在「PDF 录入」打开原卷，点「识别原卷」并指定起止页，可对照原 PDF 和重建稿。选中的页面图像、文字或截图会交给所选 Agent 处理。可在「PDF 校订」中框选公式、批注或用魔法笔提出修改，审阅并采用后再入库。解答缺失时可用「补充答案与解析」，全局浏览也支持批量补充后逐题核对。[PDF 校订教程](docs/Papilot%20工作台.md)

### Windows / macOS 经典版

- **录题**　在「TeX 录入」载入或粘贴源码。若有外部插图，指定「图片 / input 资源目录」。点「编译预览」和「检测分题并生成逐题草稿」，核对后点「保存到题库」。已有 `problem` 环境时可关闭 AI 辅助分题或分类。
- **识图或录 PDF**　在「图片识别 → 单题录入」上传截图，点「识别所有图片」。整卷走「PDF 录入」，选页并点「识别所选页并生成草稿」。默认识别和 PDF 框选调用本机 Codex CLI，首次使用可在终端运行 `codex login`。
- **组卷**　在「组卷排版 → 试卷排版工作台」选题并点「加入组卷」。也可按板块、题量和目标平均难度抽题。点「选题完成，进入排版工作台」，调整题序、填写输出文件名，再点「确认生成试卷」。题目、答案、题目（含答案）三份 TeX 保存在 `Test Paper Group/导出文件/<年>/<月>/`。XeLaTeX 编译成功后，同目录可取 PDF，外部配图在 `images/`。

### iPad 原生版

点「新增题目」填写题干、答案和解析，也可从照片、单题 TeX 或 PDF 导入。Vision 在设备上识字，多页 PDF 的识别文字追加到当前题。选题后点「加入试卷」，调整题序，按需开启「附答案与解析」并将 PDF 保存到「文件」。iPad 用原生排版器输出文字与配图。要保留复杂公式或 TikZ 的印刷效果，可附上已渲染的题图。换机或更新前，在「题库备份」导出包含原图的 JSON。[iPad 安装与使用](docs/跨平台发布.md)

## 技术路线

Windows 桌面版采用 Electron、React 和 TypeScript，通过本机 JSON RPC 调用 Python 服务。经典版由 Streamlit 提供浏览器界面。两者使用相同的 TeX 题目格式、索引和编译工具。iPad 则由 SwiftUI 实现，题目与原图保存在设备内的 `bank.json` 和 `images/`。

```mermaid
flowchart LR
    tex["已有 TeX"] --> draft["LaTeX 草稿"]
    scan["截图或 PDF 选页"] --> agent["视觉 Agent 识别"] --> draft
    draft --> proof["XeLaTeX 预览与人工校订"]
    proof --> bank["单题 .tex 与相关图"]
    bank --> index["SQLite / FTS5 检索"]
    index --> pick["选题与排序"]
    bank --> paper["组卷排版"]
    pick --> paper --> out["PDF 或 TeX 与配图"]
```

| 环节 | 实现与数据位置 |
| --- | --- |
| 题目与索引 | 每题保存在 `chapters/<主知识板块>/<年份>/`。TeX 的 `problem`、`answer`、`solutions` 环境分别保存题干、答案与解析，`Label Data` 注释记录题目 ID、标签和难度等元数据。`utils/question_index.sqlite3` 提供分页、字段筛选和中文全文检索，单题保存时增量更新。[索引实现](utils/question_index.py) |
| 物理插图 | 可辨认的示意图、仪器线稿、刻度和指针按原图用可编辑 TikZ 重绘。实物照片或关键细节确实无法可靠复刻的仪器图，从原始分辨率裁剪，在对应的题干、选项、答案或解析中用 `\includegraphics` 引用。表示垂直纸面方向时，向里用 `\times`，向外用 `\bullet`，均使用无圈符号。[识图与裁图实现](services/ocr_image_service.py) |
| 编译与校订 | XeLaTeX 编译中文和 TikZ，PyMuPDF 提取 PDF 页面或生成预览图。Windows 桌面版集成 Papilot，可对照源码、批注 PDF 并审阅 Agent 提议的改动。经典版的插图矫正 Agent 结合静态校验和编译日志定位问题，校验失败会阻止自动写回。[编译服务](services/tex_compile_service.py) · [插图校验说明](docs/物理插图矫正AGENT_Harness强化说明.md) |

## 从源码启动经典版

```sh
git clone https://github.com/YJW2000/UtopiaPhyCyclus.git
cd UtopiaPhyCyclus
```

- **Windows**　双击仓库根目录的 `启动乌托邦高中物理题库助手.bat`。首次运行会准备用户级 Python 环境并安装依赖。
- **macOS**　在仓库根目录运行 `sh tools/platform_launchers/Start-Mac.command --source`，由启动器准备环境并打开浏览器。

已有 Python 3.10–3.12 虚拟环境时，也可在仓库根目录直接运行以下命令。浏览器地址以终端输出为准。

```sh
python -m pip install -r requirements.txt
python -m streamlit run utopia_phycyclus_app.py
```

桌面端、经典版和 iPad 的源码入口分别在 [desktop/](desktop/)、[utopia_phycyclus_app.py](utopia_phycyclus_app.py) 和 [ios/](ios/)。桌面安装器的构建依赖和命令见 [发行与安装](docs/发行与安装.md)。

## 备份与更新

- **电脑题库**　关闭应用，备份 `chapters/`（含各题的「相关图」）、`utils/question_index.sqlite3`、个人 `.env` 和导出文件。若索引旁仍有同名 `-wal` 文件，一并备份。在桌面版连接旧库时，选择备份或迁移后包含 `chapters` 的题库根目录。
- **重建索引**　桌面版与一键启动器会在启动、正常退出时同步外部新增或修改的题目。批量移动或删除 `.tex` 后，可用项目 Python 环境在题库根目录运行 `python utils/init_sqlite_index.py`，从题源重建索引。旧版 CSV 的迁移步骤见 [SQLite 索引升级说明](docs/SQLite索引升级.md)。
- **检查更新**　1.2.1 可在「设置 → 版本更新」检查本学科的正式发行。Windows 安装版可下载并重启，经典 ZIP 通过包内启动器更新，iPad 先保存 JSON 备份再打开新版工程。[版本更新与发布](docs/版本更新.md)

## 项目来源、许可与支持

物理版由 [YJW2000](https://github.com/YJW2000) 维护，基于 JinLingxi（槿灵兮）及贡献者的 [MathCyclus 数学题库助手](https://github.com/JinLingxi/MathCyclus---Lingxi-Question-Bank-Assistant) 改造。项目自身代码采用 MIT 许可，保留原作者署名。[LICENSE](LICENSE) · [原作署名与改造说明](NOTICE.md)

PyMuPDF/MuPDF 使用 AGPL-3.0 / Artifex 商业双许可，本项目的组合发行版按 AGPL-3.0 提供。许可全文、第三方组件及对应源码入口见 [COPYING-AGPL-3.0](COPYING-AGPL-3.0) 和 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

问题与建议欢迎提交到 [GitHub Issues](https://github.com/YJW2000/UtopiaPhyCyclus/issues)。

### ☕ 请我喝咖啡

如果这个项目帮到了你，欢迎请我喝杯咖啡，支持物理版的后续维护。感谢你的支持！

<img src="fig/buy-me-a-coffee.png" width="263" alt="请我喝咖啡：微信赞赏二维码">
