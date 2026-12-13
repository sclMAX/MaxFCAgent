# SPDX-License-Identifier: LGPL-3.0-only
"""Check that the running FreeCAD is the one pinned in ci/targets.json (S13).

Run inside FreeCAD:
    <squashfs-root>/usr/bin/freecadcmd ci/check_runtime.py
Compares ``FreeCAD.Version()[:3]`` with ``expected_freecad`` and the embedded Python's major.minor with
``expected_python``; exits 0 on a match, 1 otherwise.
"""

import json
import os
import sys

import FreeCAD

with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "targets.json"), encoding="utf-8") as fh:
    target = json.load(fh)
freecad = list(FreeCAD.Version()[:3])
python = list(sys.version_info[:2])
ok = freecad == target["expected_freecad"] and python == target["expected_python"]
print("FreeCAD %s, Python %s; expected FreeCAD %s, Python %s -> %s"
      % (".".join(freecad), "%d.%d" % tuple(python), ".".join(target["expected_freecad"]),
         "%d.%d" % tuple(target["expected_python"]), "OK" if ok else "MISMATCH"))
sys.stdout.flush()
# FreeCADCmd drops buffered output on sys.exit; flush, then leave hard (as tests/freecad/run_tests.py).
os._exit(0 if ok else 1)
