# SPDX-License-Identifier: LGPL-3.0-only
"""S3, S4 compiled translations: each committed .qm translates every message of its .ts as the .ts says, so a .ts
edited without tools/update-translations.sh compile fails here.

followups-3 S6: FreeCAD finds and applies the .qm of its locale. FreeCAD's GUI (Gui/Language/Translator.cpp) maps
the language setting to a locale ("Spanish (Argentina)" -> "es-AR") and, for each folder given to
Gui.addLanguagePath (init_gui adds translations/), Translator::installQMFiles installs every file matching
"*_<locale>.qm" with qApp->installTranslator. freecadcmd has no FreeCADGui language API and no Qt application, so
ResolvedLocaleTests run that file lookup and that install headless: the same glob, FreeCAD.Qt.installTranslator
(Base/Translate.cpp, which calls qApp->installTranslator too) on a Qt core application, and the addon's own
i18n.translate (FreeCAD.Qt.translate). Not proven here: the language-name -> locale table and the GUI start-up
that calls installQMFiles; the GUI check in odd/tasks/i18n-es-pt.md L5 covered those."""

# Audited: the XML parsed is this repository's own catalogs (added nosec B314 B405)
import os
import unittest
import xml.etree.ElementTree as ET  # nosec B405

import FreeCAD as App
from PySide import QtCore

import freecad.maxfcagent
from freecad.maxfcagent.i18n import translate

TRANSLATIONS = os.path.join(os.path.dirname(freecad.maxfcagent.__file__), "translations")
# The same language -> FreeCAD locales map is in tools/update-translations.sh and tests/host/test_translations.py
LOCALES = {"es-ES": "es", "es-AR": "es", "pt-PT": "pt", "pt-BR": "pt"}


def messages(language):
    tree = ET.parse(os.path.join(TRANSLATIONS, "MaxFCAgent_%s.ts" % language))  # nosec B314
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


class ResolvedLocaleTests(unittest.TestCase):
    # One chat string and one command string per locale, with their translations in the .ts.
    EXPECTED = {
        "es-AR": {("MaxFCAgent", "New chat"): "Nuevo chat", ("MaxFCAgent_OpenChat", "Agent chat"): "Chat del agente"},
        "pt-BR": {("MaxFCAgent", "New chat"): "Novo chat", ("MaxFCAgent_OpenChat", "Agent chat"): "Chat do agente"},
    }

    def setUp(self):
        # FreeCAD.Qt.translate and installTranslator need a Qt application; freecadcmd has none, the GUI has one.
        if QtCore.QCoreApplication.instance() is None:
            app = QtCore.QCoreApplication([])
            self.addCleanup(app.shutdown)
        # Remove what this test installs through FreeCAD.Qt.installTranslator, before the app goes away.
        self.addCleanup(App.Qt.removeTranslators)

    def test_freecad_loads_the_qm_of_its_locale_and_translates_maxfcagent_text(self):
        for locale, expected in self.EXPECTED.items():
            with self.subTest(locale=locale):
                for (context, source), translation in expected.items():
                    self.assertEqual(translate(context, source), source)  # English before the install
                found = QtCore.QDir(TRANSLATIONS).entryList(["*_%s.qm" % locale], QtCore.QDir.Files, QtCore.QDir.Name)
                self.assertEqual(found, ["MaxFCAgent_%s.qm" % locale])
                self.assertTrue(App.Qt.installTranslator(os.path.join(TRANSLATIONS, found[0])))
                for (context, source), translation in expected.items():
                    self.assertEqual(translate(context, source), translation)
                App.Qt.removeTranslators()
                self.assertEqual(translate("MaxFCAgent", "New chat"), "New chat")


if __name__ == "__main__":
    unittest.main()
