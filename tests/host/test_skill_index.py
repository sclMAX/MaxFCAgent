"""S7 skill index: every core skill has gentle-ai style frontmatter and is in the chat's AGENT_CONTEXT (host python,
no FreeCAD)."""

import glob
import io
import os
import shutil
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SKILLS_DIR = os.path.join(REPO, "freecad", "maxfcagent", "skills")
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent import skill_index  # noqa: E402
from freecad.maxfcagent.chat import controller as chat  # noqa: E402


def core_skill_files():
    return sorted(glob.glob(os.path.join(SKILLS_DIR, "*.md")))


class SkillFrontmatterTests(unittest.TestCase):
    def test_every_core_skill_has_its_name_and_a_trigger_description(self):
        paths = core_skill_files()
        self.assertIn("sketcher", [os.path.splitext(os.path.basename(p))[0] for p in paths])
        for path in paths:
            stem = os.path.splitext(os.path.basename(path))[0]
            with self.subTest(skill=stem):
                with open(path, encoding="utf-8") as handle:
                    markdown = handle.read()
                self.assertTrue(markdown.startswith("---\n"), "no frontmatter")
                meta = skill_index.frontmatter(markdown)
                self.assertEqual(meta.get("name"), stem)
                description = meta.get("description", "")
                self.assertTrue(description.startswith("Trigger: "), description)
                self.assertNotIn("\n", description)

    def test_summary_falls_back_to_the_first_line_without_frontmatter(self):
        self.assertEqual(skill_index.summary("# Widgets\n\nMake and read widgets.\n"), "Make and read widgets.")
        self.assertEqual(skill_index.summary('---\nname: w\ndescription: "Trigger: x. Y."\n---\n# W\nBody.\n'),
                         "Trigger: x. Y.")


    def test_an_unreadable_skill_is_left_out_of_the_index_instead_of_failing(self):
        # The index is advisory text in the agent context and the MCP instructions: a bad file must not stop either.
        skills = dict(skill_index.core_skills(), broken=os.path.join(os.path.dirname(__file__), "no-such-skill.md"))
        with unittest.mock.patch.object(skill_index, "core_skills", return_value=skills):
            text = skill_index.index_text()
        self.assertIn("\n- partdesign: Trigger: ", text)
        self.assertNotIn("broken", text)


class DroppedSkillTests(unittest.TestCase):
    """A bad skill file is left out of the index, never fatal, and its file name and reason go to stderr."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-skills-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.good = self.write("good.md", b'---\nname: good\ndescription: "Trigger: good. Fine."\n---\n# Good\n')

    def write(self, name, data):
        path = os.path.join(self.tmp, name)
        with open(path, "wb") as handle:
            handle.write(data)
        return path

    def index_with(self, skills):
        with unittest.mock.patch.object(skill_index, "core_skills", return_value=skills), \
                unittest.mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            text = skill_index.index_text()
        return text, err.getvalue()

    def test_a_non_utf8_skill_is_left_out_and_logged(self):
        latin1 = self.write("latin1.md", '---\nname: latin1\ndescription: "Trigger: diseño."\n---\n'.encode("latin-1"))
        text, err = self.index_with({"good": self.good, "latin1": latin1})
        self.assertIn("\n- good: Trigger: good. Fine.", text)
        self.assertNotIn("latin1", text)
        self.assertIn("latin1.md", err)
        self.assertIn("UnicodeDecodeError", err)

    def test_an_unexpected_error_from_summary_leaves_the_skill_out_and_is_logged(self):
        odd = self.write("odd.md", b"# Odd\nexplodes\n")
        real = skill_index.summary

        def summary(markdown):
            if "explodes" in markdown:
                raise RuntimeError("parser bug")
            return real(markdown)

        with unittest.mock.patch.object(skill_index, "summary", side_effect=summary):
            text, err = self.index_with({"good": self.good, "odd": odd})
        self.assertIn("\n- good: Trigger: good. Fine.", text)
        self.assertNotIn("odd", text)
        self.assertIn("odd.md", err)
        self.assertIn("RuntimeError: parser bug", err)

    def test_a_missing_skill_is_logged_with_its_file_name(self):
        missing = os.path.join(self.tmp, "gone.md")
        text, err = self.index_with({"good": self.good, "gone": missing})
        self.assertNotIn("gone", text)
        self.assertIn("gone.md", err)
        self.assertIn("FileNotFoundError", err)

    def test_good_skills_log_nothing(self):
        text, err = self.index_with({"good": self.good})
        self.assertIn("\n- good: Trigger: good. Fine.", text)
        self.assertEqual(err, "")


class AgentContextIndexTests(unittest.TestCase):
    def test_agent_context_lists_every_core_skill_with_its_description_and_how_to_load_it(self):
        text = chat.AGENT_CONTEXT
        self.assertIn('call_command {"command": "skill_reference", "params": {"name": "<name>"}}', text)
        for path in core_skill_files():
            stem = os.path.splitext(os.path.basename(path))[0]
            with open(path, encoding="utf-8") as handle:
                description = skill_index.frontmatter(handle.read())["description"]
            with self.subTest(skill=stem):
                self.assertIn("\n- %s: %s" % (stem, description), text)


if __name__ == "__main__":
    unittest.main()
