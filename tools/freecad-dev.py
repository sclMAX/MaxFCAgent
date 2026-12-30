#!/usr/bin/env python3
"""Launch the extracted FreeCAD 26.3 GUI with MaxFCAgent in an isolated, checkout-local profile.

    python3 tools/freecad-dev.py [--mod PATH ...] [file.FCStd | macro.FCMacro ...]
    python3 tools/freecad-dev.py --mod ../MaxProFrame .eval/P4-.../part.FCStd

The profile is .freecad-test/26.3-profile/ (gitignored): its own config, data, cache and temp dirs, and
data/FreeCAD/Mod/MaxFCAgent is a symlink to this checkout. Each --mod directory (e.g. a workbench such as
MaxProFrame) is symlinked into that Mod dir under the basename of the path as given (for "/", of the path it
resolves to); an existing entry with that name that is not a link to the same directory, two --mod
directories with the same name, or one directory under two names (an alias and its real path, or a directory
already linked under another name, MaxFCAgent included), is refused, and nothing is linked or launched.
FreeCAD runs under the shared lock (S10): flock -w 1800 <lock> nice -n 10 <AppRun ...>, with the lock path of
tools/freecadcmd-locked.
Output goes to the profile's FreeCAD.log. Start the bridge from Tools > MaxFCAgent (MaxFCAgent_StartBridge).
"""

import argparse
import os
import stat
# Audited: a developer's tool; runs flock and the extracted FreeCAD with argument lists and no shell (added nosec B404)
import subprocess  # nosec B404
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPRUN = ROOT / ".freecad-test" / "26.3" / "squashfs-root" / "AppRun"
PROFILE = ROOT / ".freecad-test" / "26.3-profile"
LOCK_BUSY = 75  # flock -E: exit code when the lock is held by someone else


def lock_path(environ):
    """The shared FreeCAD lock (S10), as in tools/freecadcmd-locked."""
    if environ.get("XDG_RUNTIME_DIR"):
        return os.path.join(environ["XDG_RUNTIME_DIR"], "freecad-agents.lock")
    # Audited: a lock file, no data is read from it or written to it; its folder is made 0700 (added nosec B108)
    return "/tmp/freecad-agents-%d/freecad-agents.lock" % os.getuid()  # nosec B108


def make_lock_dir(environ, lock):
    """Make the folder of ``lock``. The fallback in /tmp must be this user's: anyone can make it first."""
    folder = os.path.dirname(lock)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    if not environ.get("XDG_RUNTIME_DIR"):
        info = os.lstat(folder)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise PermissionError("%s is not a folder of yours" % folder)


def check_link(parser, link, target):
    """Refuse an existing Mod entry that is not a symlink to target; True if the link must be created."""
    if not link.exists() and not link.is_symlink():
        return True
    if not link.is_symlink() or link.resolve() != target:
        parser.error(f"Refusing to replace existing module path: {link}")
    return False


def main():
    parser = argparse.ArgumentParser(
        description="Run FreeCAD 26.3 with MaxFCAgent in an isolated test profile.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="example: python3 tools/freecad-dev.py --mod ../MaxProFrame .eval/P4-.../part.FCStd",
    )
    parser.add_argument("files", nargs="*", help="Optional FCStd documents or FCMacro files to open")
    parser.add_argument("--mod", metavar="PATH", action="append", default=[],
                        help="Directory (e.g. a workbench) to symlink into the profile's Mod dir under its "
                             "basename; repeatable")
    args = parser.parse_args()
    if not os.access(APPRUN, os.X_OK):
        parser.error(f"FreeCAD 26.3 not extracted: {APPRUN} (see S4 in odd/tasks/phase0-spike.md)")

    # Validate every link before touching the profile, so a refusal leaves it unchanged.
    modules = PROFILE / "data/FreeCAD/Mod"
    targets = {"MaxFCAgent": ROOT}
    sources = {}  # name -> the --mod path that claimed it
    names = {ROOT: "MaxFCAgent"}  # directory -> the one name it is, or will be, linked under
    if modules.is_dir():
        for entry in sorted(modules.iterdir()):
            if entry.is_symlink():
                names.setdefault(entry.resolve(), entry.name)
    for path in args.mod:
        if not os.path.isdir(path):
            parser.error(f"--mod {path} is not an existing directory")
        target = Path(path).resolve()
        name = os.path.basename(os.path.normpath(os.path.abspath(path)))
        if name in ("", ".", ".."):
            name = target.name
        if not name:
            parser.error(f"--mod {path} has no name to link it under")
        if targets.setdefault(name, target) != target:
            if name in sources:
                parser.error(f"--mod {sources[name]} and --mod {path} are different directories with the same "
                             f"name {name}")
            parser.error(f"Refusing to replace existing module path: {modules / name}")
        other = names.setdefault(target, name)
        if other != name:
            parser.error(f"Refusing to link {target} twice, as {other} and as {name} (--mod {path})")
        sources.setdefault(name, path)
    missing = [name for name, target in targets.items() if check_link(parser, modules / name, target)]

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
    modules.mkdir(parents=True, exist_ok=True)
    for name in missing:
        (modules / name).symlink_to(targets[name], target_is_directory=True)

    log = PROFILE / "FreeCAD.log"
    print(f"FreeCAD 26.3: {log}", flush=True)
    lock = lock_path(os.environ)
    try:
        make_lock_dir(os.environ, lock)
    except OSError as exc:
        raise SystemExit("cannot open the shared FreeCAD lock %s: %s; not starting FreeCAD" % (lock, exc))
    # Audited: flock comes from the developer's own PATH, no shell and no outside input (added nosec B603 B607)
    if subprocess.run(["flock", "-n", "-E", str(LOCK_BUSY), lock, "true"]).returncode == LOCK_BUSY:  # nosec B603 B607
        print(f"Waiting for the shared FreeCAD lock {lock} (another FreeCAD session holds it; up to 1800 s)...",
              flush=True)
    command = [
        "flock", "-w", "1800", lock, "nice", "-n", "10",
        str(APPRUN),
        "--user-cfg",
        str(PROFILE / "config/user.cfg"),
        "--system-cfg",
        str(PROFILE / "config/system.cfg"),
        *args.files,
    ]
    with log.open("a") as output:
        # Audited: fixed command, plus the files the developer gives in the command line, no shell (added nosec B603)
        code = subprocess.run(command, env=env, stdout=output, stderr=subprocess.STDOUT).returncode  # nosec B603
    if code:
        print(f"FreeCAD exited with code {code}; see the log: {log}", file=sys.stderr, flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
