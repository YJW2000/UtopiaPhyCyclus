#!/bin/sh
set -eu
cd "$(dirname "$0")"
entry=tools/platform_launchers/launch.py
if [ ! -f "$entry" ]; then cd ../..; fi
if [ ! -f "$entry" ]; then
    echo "请先完整解压题库 ZIP，再运行此启动器。" >&2
    exit 1
fi
# Finder's Terminal may not inherit the paths set by the user's login shell.
export PATH="/Library/Frameworks/Python.framework/Versions/3.12/bin:/Library/Frameworks/Python.framework/Versions/3.11/bin:/Library/Frameworks/Python.framework/Versions/3.10/bin:/opt/homebrew/bin:/usr/local/bin:/Library/TeX/texbin:$PATH"
if [ -x .venv/bin/python ]; then exec .venv/bin/python "$entry" "$@"; fi
for python in python3.12 python3.11 python3.10 python3; do
    if command -v "$python" >/dev/null 2>&1 && "$python" -c 'import sys; sys.exit(not ((3,10) <= sys.version_info[:2] <= (3,12) and sys.maxsize > 2**32))' 2>/dev/null; then
        exec "$python" "$entry" "$@"
    fi
done
echo "请安装 64 位 Python 3.12（python.org），再重新启动题库。" >&2
exit 1
