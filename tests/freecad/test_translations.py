# SPDX-License-Identifier: LGPL-3.0-only
"""S3, S4 compiled translations: each committed .qm translates every message of its .ts as the .ts says, so a .ts
edited without tools/update-translations.sh compile fails here."""

import os
import unittest
import xml.etree.ElementTree as ET

from PySide import QtCore

import freecad.maxfcagent

TRANSLATIONS = os.path.join(os.path.dirname(freecad.maxfcagent.__file__), "translations")
# The same language -> FreeCAD locales map is in tools/update-translations.sh and tests/host/test_translations.py
LOCALES = {"es-ES": "es", "es-AR": "es", "pt-PT": "pt", "pt-BR": "pt"}


def messages(language):
    tree = ET.parse(os.path.join(TRANSLATIONS, "MaxFCAgent_%s.ts" % language))
    for context in tree.getroot().iter("context"):
        for message in context.iter("message"):
            yield context.findtext("name"), message.findtext("source"), message.findtext("translation")


class CompiledTranslationTests(unittest.TestCase):
    def test_each_qm_matches_its_ts(self):
        for locale, language in LOCALES.items():
            translator = QtCore.QTranslator()
            self.assertTrue(translator.load(os.path.join(TRANSLATIONS, "MaxFCAgent_%s.qm" % locale)), locale)
            for context, source, translation in messages(language):
                with self.subTest(locale=locale, source=source):
                    self.assertEqual(translator.translate(context, source), translation)


if __name__ == "__main__":
    unittest.main()
