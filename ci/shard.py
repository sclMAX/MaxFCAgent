# SPDX-License-Identifier: LGPL-3.0-only
"""One part of a test suite, so that CI runs the parts at the same time.

    python3 ci/shard.py 2/3    # the second of three parts of the host suite

tests/freecad/run_tests.py takes the same "2/3" from the environment variable TEST_SHARD. The test classes are dealt
out in turn, sorted by name: every class is in exactly one part, whatever is added (tests/host/test_shard.py)."""

import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _tests(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from _tests(test)
        else:
            yield test


def part(suite, spec):
    """The part ``spec`` ("i/n", from 1) of ``suite``."""
    match = re.fullmatch(r"(\d+)/(\d+)", spec)
    index, count = (int(n) for n in match.groups()) if match else (0, 0)
    if not 1 <= index <= count:
        raise ValueError("a part is i/n with 1 <= i <= n, got %r" % spec)
    classes = {}
    for test in _tests(suite):
        # a module that failed to import is one _FailedTest per module, all of one class: its id tells them apart
        name = test.id() if type(test).__module__ == "unittest.loader" else unittest.util.strclass(type(test))
        classes.setdefault(name, []).append(test)
    names = sorted(classes)[index - 1::count]
    return unittest.TestSuite(unittest.TestSuite(classes[name]) for name in names)


def main(spec):
    suite = unittest.defaultTestLoader.discover(os.path.join(ROOT, "tests", "host"))
    result = unittest.TextTestRunner(verbosity=2).run(part(suite, spec))
    return 0 if result.wasSuccessful() and result.testsRun else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
