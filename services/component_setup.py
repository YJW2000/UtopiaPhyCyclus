"""Set up this bank's local settings and exercise the optional classic app tools."""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from services.desktop_tool_paths import fresh_tool_path
from services.local_codex import _find_codex


def check_pdf(root, env):
    compiler = shutil.which('xelatex', path=env['PATH'])
    if not compiler:
        raise RuntimeError('未检测到 XeLaTeX，请按《跨平台发布》的 PDF 配置步骤安装。')
    with TemporaryDirectory(prefix='utopia-pdf-') as temp:
        work = Path(temp)
        shutil.copy2(root / 'UtopiaPhyCyclus_book.cls', work)
        source = work / 'check.tex'
        source.write_text(r'''\documentclass[fontset=fandol]{UtopiaPhyCyclus_book}
\begin{document}
题库编译测试：$x^2+1$。\begin{tikzpicture}\draw (0,0)--(1,0);\end{tikzpicture}
\end{document}
''', encoding='utf-8')
        result = subprocess.run([compiler, '-no-shell-escape', '-interaction=nonstopmode', '-halt-on-error',
                                 source.name], cwd=work, env=env, capture_output=True, timeout=180)
        if result.returncode or not (work / 'check.pdf').is_file():
            output = result.stdout.decode('utf-8', 'replace').splitlines()
            raise RuntimeError('XeLaTeX 编译失败：\n' + '\n'.join(output[-22:]))
        import fitz
        with fitz.open(work / 'check.pdf') as pdf:
            if len(pdf) != 1 or '题库编译测试' not in ''.join(pdf[0].get_text().split()):
                raise RuntimeError('PDF 未包含预期的中文文本。')


def check_codex(env):
    executable = _find_codex(env['PATH'])
    if not executable:
        raise RuntimeError('未检测到经典版识题所用的 Codex CLI，请按《跨平台发布》安装。')
    result = subprocess.run([executable, 'login', 'status'], env=env, capture_output=True, timeout=30)
    if result.returncode:
        raise RuntimeError('Codex 登录状态检查失败，请运行 codex login 后再次验收。')


def configure_components(root):
    from dotenv import load_dotenv
    config = root / '.env'
    template = (root / 'env.example').read_bytes()
    try:
        with config.open('xb') as output:
            output.write(template)
    except FileExistsError:
        pass
    load_dotenv(config)
    env = dict(os.environ, PATH=fresh_tool_path())
    print('已准备本地配置 .env。')
    ready = True
    for name, check, args in [('中文 PDF 和 TikZ', check_pdf, (root, env)), ('Codex 登录', check_codex, (env,))]:
        try:
            check(*args)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            print(f'[待配置] {name}：{error}', flush=True)
            ready = False
        else:
            print(f'[通过] {name}', flush=True)
    return 0 if ready else 1
