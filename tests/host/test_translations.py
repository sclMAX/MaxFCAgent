"""S3, S4 translation catalogs (freecad/maxfcagent/translations): every UI string the source marks with
translate(...) or QT_TRANSLATE_NOOP(...) has a finished Spanish and Portuguese translation with the same
placeholders, and each FreeCAD locale of the two languages has its compiled .qm."""

# Audited: the XML parsed is this repository's own catalogs (added nosec B314 B405)
import ast
import os
import re
import sys
import unittest
import xml.etree.ElementTree as ET  # nosec B405

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PACKAGE = os.path.join(REPO, "freecad", "maxfcagent")
TRANSLATIONS = os.path.join(PACKAGE, "translations")
# The same language -> FreeCAD locales map is in tools/update-translations.sh and tests/freecad/test_translations.py
LANGUAGES = {"es": ("es-ES", "es-AR"), "pt": ("pt-PT", "pt-BR")}
MARKERS = ("translate", "QT_TRANSLATE_NOOP")
PLACEHOLDER = re.compile(r"%(?:\d*\.?\d*[sdgrf]|%)")


def marked_strings():
    """{(context, text): "file:line"} of the marker calls with literal arguments, and the calls without them."""
    found, other = {}, []
    for folder, _, files in os.walk(PACKAGE):
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(folder, name)
            with open(path, encoding="utf-8") as source:
                tree = ast.parse(source.read(), path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                # i18n's helpers are imported by name; painter.translate(dx, dy) is not one of them
                func = node.func.id if isinstance(node.func, ast.Name) else None
                if func not in MARKERS or os.path.basename(path) == "i18n.py":
                    continue
                where = "%s:%d" % (os.path.relpath(path, REPO), node.lineno)
                args = node.args
                if len(args) == 2 and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in args):
                    found[(args[0].value, args[1].value)] = where
                else:
                    other.append(where)
    return found, other


def catalog(language):
    """{(context, source): (translation text, its type attribute)} of MaxFCAgent_<language>.ts."""
    tree = ET.parse(os.path.join(TRANSLATIONS, "MaxFCAgent_%s.ts" % language))  # nosec B314
    messages = {}
    for context in tree.getroot().iter("context"):
        name = context.findtext("name")
        for message in context.iter("message"):
            translation = message.find("translation")
            messages[(name, message.findtext("source"))] = (translation.text or "", translation.get("type"))
    return messages


class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.marked, cls.unmarked = marked_strings()

    def test_the_source_marks_ui_strings(self):
        self.assertGreater(len(self.marked), 100)
        self.assertIn(("MaxFCAgent", "New chat"), self.marked)
        self.assertIn(("MaxFCAgent_OpenChat", "Agent chat"), self.marked)

    def test_translate_on_a_variable_names_its_marked_table(self):
        """lupdate extracts literals only, so a translate() call on a variable must say on its line that its values
        are marked with QT_TRANSLATE_NOOP (the convention in i18n.py). This checks the comment, not where the
        values come from."""
        for where in self.unmarked:
            path, line = where.rsplit(":", 1)
            with open(os.path.join(REPO, path), encoding="utf-8") as source:
                text = source.read().splitlines()[int(line) - 1]
            self.assertIn("QT_TRANSLATE_NOOP", text, where)

    def test_every_marked_string_is_translated(self):
        for language in LANGUAGES:
            messages = catalog(language)
            for key, where in sorted(self.marked.items()):
                with self.subTest(language=language, string=key):
                    self.assertIn(key, messages, "%s is not in MaxFCAgent_%s.ts" % (where, language))
                    text, kind = messages[key]
                    self.assertIsNone(kind, "%s is %s in MaxFCAgent_%s.ts" % (where, kind, language))
                    self.assertTrue(text.strip())

    def test_translations_keep_the_placeholders(self):
        for language in LANGUAGES:
            for (context, source), (text, _) in catalog(language).items():
                with self.subTest(language=language, source=source):
                    self.assertEqual(sorted(PLACEHOLDER.findall(text)), sorted(PLACEHOLDER.findall(source)))

    def test_each_locale_has_its_compiled_file(self):
        for language, locales in LANGUAGES.items():
            for locale in locales:
                with self.subTest(locale=locale):
                    self.assertTrue(os.path.isfile(os.path.join(TRANSLATIONS, "MaxFCAgent_%s.qm" % locale)))


if __name__ == "__main__":
    sys.exit(unittest.main())
