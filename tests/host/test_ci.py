# SPDX-License-Identifier: LGPL-3.0-only
"""ci/shard.py and ci/changes.py: no test is lost between the parts, and no change skips a suite it needs."""

import importlib.util
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def load(name):
    spec = importlib.util.spec_from_file_location("ci_" + name, os.path.join(REPO, "ci", name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def suite_of(*sizes):
    """A nested suite with a class of each of ``sizes`` tests."""
    classes = [type("Case%d" % i, (unittest.TestCase,), {"test_%d" % n: lambda self: None for n in range(size)})
               for i, size in enumerate(sizes)]
    return unittest.TestSuite([unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c))
                               for c in classes])


class ShardTest(unittest.TestCase):
    def setUp(self):
        self.shard = load("shard")

    def ids(self, suite):
        return [test.id() for test in self.shard._tests(suite)]

    def test_the_parts_hold_every_test_once_and_keep_a_class_together(self):
        suite = suite_of(3, 1, 4, 1, 5)
        for count in (1, 2, 3, 7):
            with self.subTest(count=count):
                parts = [self.ids(self.shard.part(suite, "%d/%d" % (i + 1, count))) for i in range(count)]
                self.assertEqual(sorted(sum(parts, [])), sorted(self.ids(suite)))
                classes = [{name.rsplit(".", 1)[0] for name in part} for part in parts]
                self.assertEqual(sum(len(c) for c in classes), 5, "no class is in two parts")

    def test_a_module_that_does_not_import_fails_in_one_part(self):
        broken = unittest.defaultTestLoader.loadTestsFromNames(["no_such_module_a", "no_such_module_b"])
        parts = [self.ids(self.shard.part(broken, spec)) for spec in ("1/2", "2/2")]
        self.assertEqual([len(part) for part in parts], [1, 1])

    def test_a_bad_part_is_refused(self):
        for spec in ("", "0/3", "4/3", "2", "a/b", "1/0"):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                self.shard.part(suite_of(1), spec)


class ChangesTest(unittest.TestCase):
    def test_what_each_change_needs(self):
        needed = load("changes").needed
        everything = {"host", "freecad", "bandit"}
        for paths, suites in (
            (["docs/chat.md", "odd/tasks/x.md", "README.md", "design/kofi-cover/cover.png", "LICENSE",
              ".github/ISSUE_TEMPLATE/bug.yml", ".github/FUNDING.yml"], set()),
            (["docs/example.py"], {"bandit"}),
            (["CHANGELOG.md"], {"host"}),
            (["package.xml", "docs/chat.md"], {"host"}),
            (["tests/host/test_theme.py"], {"host", "bandit"}),
            (["mcp/maxfcagent_mcp.py"], everything),  # freecad/maxfcagent/mcp_http.py loads it in FreeCAD
            (["tests/freecad/test_tools.py"], {"freecad", "bandit"}),
            (["tests/freecad/test_tools.py", "tests/host/test_theme.py"], everything),
            (["freecad/maxfcagent/chat/dock.py"], everything),
            (["freecad/maxfcagent/skills/fem.md"], everything),  # the tests run its examples
            (["ci/targets.json"], everything),
            (["ci/shard.py"], everything),
            ([".github/workflows/ci.yml"], everything),
            (["tools/check_part.py"], everything),
            (["something/new"], everything),
        ):  # fmt: skip
            with self.subTest(paths=paths):
                self.assertEqual(needed(paths), suites)


if __name__ == "__main__":
    unittest.main()
