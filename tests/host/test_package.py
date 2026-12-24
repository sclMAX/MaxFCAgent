# SPDX-License-Identifier: LGPL-3.0-only
"""package.xml, what FreeCAD's Addon Manager reads, agrees with the addon it describes."""

# Audited: the XML parsed is this repository's own package.xml (added nosec B314 B405)
import os
import sys
import unittest
import xml.etree.ElementTree as ET  # nosec B405

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent import __version__  # noqa: E402


class PackageTest(unittest.TestCase):
    def setUp(self):
        self.package = ET.parse(os.path.join(REPO, "package.xml")).getroot()  # nosec B314

    def test_the_version_is_that_of_the_addon_and_has_its_changes(self):
        self.assertEqual(self.package.findtext("{*}version"), __version__)
        with open(os.path.join(REPO, "CHANGELOG.md"), encoding="utf-8") as changes:
            self.assertIn("\n## %s (%s)" % (__version__, self.package.findtext("{*}date")), changes.read())

    def test_the_icon_exists(self):
        self.assertTrue(os.path.isfile(os.path.join(REPO, self.package.findtext("{*}icon"))))


if __name__ == "__main__":
    unittest.main()
