#!/usr/bin/env python3
"""Launch the extracted FreeCAD 26.3 GUI with MaxFCAgent in an isolated, checkout-local profile.

    python3 tools/freecad-dev.py [file.FCStd | macro.FCMacro ...]

The profile is .freecad-test/26.3-profile/ (gitignored): its own config, data, cache and temp dirs, and
data/FreeCAD/Mod/MaxFCAgent is a symlink to this checkout. FreeCAD runs under the shared lock (S10):
flock -w 1800 /run/user/1000/freecad-agents.lock nice -n 10 <AppRun ...>. Output goes to the profile's
FreeCAD.log. Start the bridge from the MaxFCAgent toolbar (MaxFCAgent_StartBridge).
"""

import argparse
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPRUN = ROOT / ".freecad-test" / "26.3" / "squashfs-root" / "AppRun"
PROFILE = ROOT / ".freecad-test" / "26.3-profile"
LOCK = ["flock", "-w", "1800", "/run/user/1000/freecad-agents.lock", "nice", "-n", "10"]


def main():
    parser = argparse.ArgumentParser(description="Run FreeCAD 26.3 with MaxFCAgent in an isolated test profile.")
    parser.add_argument("files", nargs="*", help="Optional FCStd documents or FCMacro files to open")
    args = parser.parse_args()
    if not os.access(APPRUN, os.X_OK):
        parser.error(f"FreeCAD 26.3 not extracted: {APPRUN} (see S4 in odd/tasks/phase0-spike.md)")

    env = os.environ.copy()
    for key, relative in {
        "HOME": "home",
        "XDG_CONFIG_HOME": "config",
        "XDG_DATA_HOME": "data",
        "XDG_CACHE_HOME": "cache",
        "FREECAD_USER_HOME": "home",
        "FREECAD_USER_DATA": "data/FreeCAD",
        "FREECAD_USER_TEMP": "tmp",
        "TMPDIR": "tmp",
    }.items():
        directory = PROFILE / relative
        directory.mkdir(parents=True, exist_ok=True)
        env[key] = str(directory)
    # Do not inject the host interpreter's packages into the bundled Python.
    env.pop("PYTHONHOME", None)
    env.pop("PYTHONPATH", None)
    modules = PROFILE / "data/FreeCAD/Mod"
    modules.mkdir(parents=True, exist_ok=True)
    link = modules / "MaxFCAgent"
    if not link.exists() and not link.is_symlink():
        link.symlink_to(ROOT, target_is_directory=True)
    elif not link.is_symlink() or link.resolve() != ROOT:
        parser.error(f"Refusing to replace existing module path: {link}")

    log = PROFILE / "FreeCAD.log"
    print(f"FreeCAD 26.3: {log}", flush=True)
    command = [
        *LOCK,
        str(APPRUN),
        "--user-cfg",
        str(PROFILE / "config/user.cfg"),
        "--system-cfg",
        str(PROFILE / "config/system.cfg"),
        *args.files,
    ]
    with log.open("a") as output:
        return subprocess.run(command, env=env, stdout=output, stderr=subprocess.STDOUT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
