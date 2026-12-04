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
for python in .venv/bin/python python3.12 python3.11 python3.10 python3; do
    if [ "${UTOPIA_MANAGED_PYTHON:-0}" = 1 ]; then break; fi
    # /usr/bin/python3 can trigger an interactive Xcode tools install on a clean Mac.
    command_path=$(command -v "$python" 2>/dev/null) || continue
    if [ "$command_path" = /usr/bin/python3 ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi
    if "$python" -I -c 'import sys; sys.exit(not (sys.implementation.name == "cpython" and (3,10) <= sys.version_info[:2] <= (3,12) and sys.maxsize > 2**32))' 2>/dev/null; then
        exec "$python" "$entry" "$@"
    fi
done
tag=20261201
version=3.12.16
case "$(uname -m)" in
    arm64) arch=aarch64; digest=36a3944fac60849b70a557f7b3ae6bbe71ffd8776a903b836e9517067de83f65 ;;
    x86_64) arch=x86_64; digest=67787e702e1deee0e5b718668371b122ae3df669298890c47a5a1b03874b1607 ;;
    *) echo "需要 Intel 或 Apple Silicon 的 64 位 Mac。" >&2; exit 1 ;;
esac
name="cpython-$version+$tag-$arch-apple-darwin-install_only_stripped"
cache="${UTOPIA_SHARED_ENV_DIR:-$HOME/Library/Caches/UtopiaCyclus/Python}/interpreters"
runtime="$cache/$name"
if [ ! -x "$runtime/bin/python3" ]; then
    mkdir -p "$cache"
    stage=$(mktemp -d "$cache/.python-XXXXXXXX")
    trap 'status=$?; rm -rf "$stage"; exit "$status"' EXIT
    echo "正在为当前用户下载 Python ${version}……"
    url="https://github.com/astral-sh/python-build-standalone/releases/download/$tag/$name.tar.gz"
    for attempt in 1 2 3; do
        archive="python-$attempt.tar.gz"
        if curl -fL --connect-timeout 20 --speed-limit 1024 --speed-time 60 --max-time 600 \
                -o "$stage/$archive" "$url"; then break; fi
        if [ "$attempt" = 3 ]; then
            echo "Python 下载失败，请检查网络并重试。" >&2
            exit 1
        fi
        sleep "$attempt"
    done
    (cd "$stage" && printf '%s  %s\n' "$digest" "$archive" | shasum -a 256 -c -)
    tar -xzf "$stage/$archive" -C "$stage"
    # POSIX rename publishes the complete tree, including during simultaneous first launches.
    "$stage/python/bin/python3" -I -c '
import errno, os, sys
try:
    os.rename(sys.argv[1], sys.argv[2])
except OSError as error:
    if error.errno not in (errno.ENOTEMPTY, errno.EEXIST) or not os.path.isfile(os.path.join(sys.argv[2], "bin/python3")):
        raise' "$stage/python" "$runtime"
    rm -rf "$stage"
    trap - EXIT
fi
exec "$runtime/bin/python3" "$entry" "$@"
