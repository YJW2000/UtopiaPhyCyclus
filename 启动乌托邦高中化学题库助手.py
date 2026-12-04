"""Open the source workbench with the same runtime setup as the platform launcher."""
import os
from pathlib import Path
import subprocess
import sys


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    if os.name == "nt":
        command = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", r"tools\platform_launchers\Start-Windows.cmd"]
    else:
        command = ["sh", "tools/platform_launchers/Start-Mac.command"]
    raise SystemExit(subprocess.call([*command, "--source", *sys.argv[1:]], cwd=root))
