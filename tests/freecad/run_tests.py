# SPDX-License-Identifier: LGPL-3.0-only
"""Run the FreeCAD-side test suite headless.

Usage (S10 resource rule: under the shared FreeCAD lock):
    tools/freecadcmd-locked tests/freecad/run_tests.py

tools/freecadcmd-locked runs .freecad-test/26.3/squashfs-root/usr/bin/freecadcmd under
``flock -w 1800 $XDG_RUNTIME_DIR/freecad-agents.lock nice -n 10`` (without XDG_RUNTIME_DIR the lock is
/tmp/freecad-agents-<uid>/freecad-agents.lock). CI runs that freecadcmd directly. The exit code is 0 only
when at least one test ran and all passed.
With TEST_SHARD=2/4 it runs the second of four parts of the suite (ci/shard.py), as CI does.
"""

import os
import shutil
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))


def _expose_package():
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    # FreeCAD imports its ``freecad`` namespace package at startup, so its
    # __path__ was computed before the repo root was on sys.path.
    import freecad

    pkg_dir = os.path.join(ROOT, "freecad")
    if pkg_dir not in freecad.__path__:
        freecad.__path__.insert(0, pkg_dir)


def main():
    # Without LANG (or with LANG=C) Python's stdout and stderr are ASCII, and printing a test's non-ASCII text
    # (an error message, a docstring) stopped the run before the summary line: escape such characters instead.
    # Only a stream that can: FreeCAD may have replaced them with its own, which has no reconfigure.
    for stream in (sys.stdout, sys.stderr):
        if getattr(stream, "reconfigure", None):
            stream.reconfigure(errors="backslashreplace")
    _expose_package()
    sys.path.insert(0, HERE)
    import _support

    allowed = _support.allow_test_folder()  # the tools may write only in allowed folders (path_policy)
    suite = unittest.defaultTestLoader.discover(HERE, pattern="test_*.py", top_level_dir=HERE)
    if os.environ.get("TEST_SHARD"):
        sys.path.insert(0, os.path.join(ROOT, "ci"))
        import shard

        suite = shard.part(suite, os.environ["TEST_SHARD"])
    result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2).run(suite)
    print(
        "MAXFCAGENT TESTS: ran=%d failures=%d errors=%d skipped=%d -> %s"
        % (
            result.testsRun,
            len(result.failures),
            len(result.errors),
            len(result.skipped),
            "OK" if result.wasSuccessful() else "FAILED",
        )
    )
    shutil.rmtree(allowed, True)
    sys.stdout.flush()
    sys.stderr.flush()
    # FreeCADCmd drops buffered output on sys.exit; flush, then leave hard.
    os._exit(0 if result.wasSuccessful() and result.testsRun else 1)


main()
