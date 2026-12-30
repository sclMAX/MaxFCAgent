# SPDX-License-Identifier: LGPL-3.0-only
"""Which suites a change needs: reads the changed paths from standard input, one per line, and prints
``host=true|false``, ``freecad=true|false`` and ``bandit=true|false`` for $GITHUB_OUTPUT.

A path no rule names needs everything, so a new kind of file is tested until someone says it does not need it. The
branches main and release, the tags, a run by hand and a pull request into another branch than main do not ask: they
run everything (.github/workflows/ci.yml)."""

import re
import sys

ALL = {"host", "freecad", "bandit"}
# The first rule that matches a path decides. Nothing in freecad/ or mcp/ is here: both suites use them.
RULES = (
    (r"tests/host/", {"host", "bandit"}),
    (r"tests/freecad/", {"freecad", "bandit"}),
    (r"CHANGELOG\.md$|package\.xml$", {"host"}),  # tests/host/test_package.py reads them
    (r"(docs|odd|design)/.*\.py$", {"bandit"}),  # it reads the whole repository
    (r"docs/|odd/|design/|[^/]+\.md$|LICENSE$|\.gitignore$|\.github/(ISSUE_TEMPLATE/|FUNDING\.yml$)", set()),
)


def needed(paths):
    found = set()
    for path in paths:
        found |= next((suites for pattern, suites in RULES if re.match(pattern, path)), ALL)
    return found


if __name__ == "__main__":
    suites = needed(line.strip() for line in sys.stdin if line.strip())
    for suite in sorted(ALL):
        print("%s=%s" % (suite, "true" if suite in suites else "false"))
