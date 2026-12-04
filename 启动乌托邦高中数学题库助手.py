"""Open the source workbench with the shared platform launcher."""
import os
from pathlib import Path
import subprocess
import sys


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    if os.name == "nt":
        command = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", "启动乌托邦高中数学题库助手.bat"]
    else:
        command = ["sh", "tools/platform_launchers/Start-Mac.command", "--source"]
    raise SystemExit(subprocess.call([*command, *sys.argv[1:]], cwd=root))
