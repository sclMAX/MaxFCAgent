# SPDX-License-Identifier: LGPL-3.0-only
"""S6 (odd/tasks/release-0.1.md): with the FreeCAD window, path_policy.check asks the user before a tool uses a
folder. What is asked, how long each answer lasts and that everything else is a refusal; the dialog itself, with Qt,
is in tests/freecad/test_approval.py."""

import os
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: the policy's fixture, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

import test_path_policy  # noqa: E402
from freecad.maxfcagent import approval, context, path_policy  # noqa: E402
from freecad.maxfcagent.errors import ToolError  # noqa: E402
from freecad.maxfcagent.registry import Registry  # noqa: E402

REFUSED = "the user did not allow"
ASK_THE_USER = "Do not try again: ask the user"


class AskingCase(test_path_policy.PolicyTestCase):
    def setUp(self):
        super().setUp()
        self.app = sys.modules["FreeCAD"]
        self.app.GuiUp = True
        self.app.Console = mock.MagicMock()
        self.asked = []  # (path, folder, write) of each dialog
        self.answer = approval.ONCE  # what the user answers, or a function that gives it

        def ask(path, folder, write, started):
            self.asked.append((path, folder, write))
            return self.answer() if callable(self.answer) else self.answer

        patcher = mock.patch.object(approval, "ask", ask)
        patcher.start()
        self.addCleanup(patcher.stop)

    def read(self, path, **options):
        return path_policy.check(path, write=False, **options)

    def write(self, path, **options):
        return path_policy.check(path, write=True, **options)

    def assertNotAllowed(self, check, path, use):
        with self.assertRaises(ToolError) as cm:
            check(path)
        self.assertEqual((cm.exception.code, cm.exception.details), ("invalid_params", {"path": "params.path"}))
        for words in (path, use, REFUSED, ASK_THE_USER):
            self.assertIn(words, cm.exception.message)


class AskTest(AskingCase):
    def test_the_user_is_asked_with_the_real_path_and_its_folder(self):
        path = self.file(self.allowed, "a.step")
        link = os.path.join(self.root, "link")
        os.symlink(self.allowed, link)
        given = os.path.join(link, "a.step")
        self.assertEqual(self.read(given), given)
        self.assertEqual(self.write(given), given)
        self.assertEqual(self.asked, [(path, self.allowed, False), (path, self.allowed, True)])

    def test_a_folder_given_as_the_path_is_the_folder_asked_for(self):
        self.read(self.allowed)
        self.assertEqual(self.asked, [(self.allowed, self.allowed, False)])

    def test_without_the_window_nothing_is_asked(self):
        self.app.GuiUp = False
        self.answer = None
        self.read(self.file(self.allowed, "a.step"))
        self.write(os.path.join(self.allowed, "b.step"))
        self.assertEqual(self.asked, [])

    def test_a_refusal_tells_the_agent_to_ask_the_user(self):
        path = self.file(self.allowed, "a.step")
        self.answer = None
        self.assertNotAllowed(self.read, path, "read")
        self.assertNotAllowed(self.write, path, "write")
        self.assertEqual(len(self.asked), 2, "a refusal is not remembered as anything else")

    def test_an_error_while_asking_is_a_refusal(self):
        self.answer = mock.Mock(side_effect=RuntimeError("no dialog"))
        self.assertNotAllowed(self.read, self.file(self.allowed, "a.step"), "read")
        self.assertIn("RuntimeError: no dialog", self.app.Console.PrintError.call_args.args[0])

    def test_an_answer_that_is_none_of_the_three_is_a_refusal(self):
        self.answer = True
        self.assertNotAllowed(self.read, self.file(self.allowed, "a.step"), "read")

    def test_the_folder_rules_refuse_first_without_asking(self):
        self.read_only = [self.folder("allowed/library")]
        self.assertRefused(self.file(self.outside, "a.step"), False, ["is outside the folders"])
        self.assertRefused(os.path.join(self.outside, "b.step"), True, ["is outside the folders"])
        self.assertRefused(os.path.join(self.read_only[0], "b.step"), True, ["marked read-only"])
        self.assertEqual(self.asked, [])

    def test_an_approval_never_lifts_the_folder_rules(self):
        self.preferences = [self.outside]
        self.answer = approval.CHAT
        path = os.path.join(self.outside, "a.step")
        self.write(path)
        self.preferences = []
        self.assertRefused(path, True, ["is outside the folders"])
        self.preferences, self.read_only = [self.outside], [self.outside]
        self.assertRefused(path, True, ["marked read-only"])

    def test_what_is_not_asked(self):
        self.answer = None
        path = self.file(self.outside, "font.ttf")
        self.read(path, also=(self.outside,))  # FreeCAD's own resources
        path_policy.grant_session_folder(self.outside)  # a folder the user gave to the chat
        self.read(path)
        self.write(path)
        path_policy.check_folders(self.file(self.allowed, "own.FCStd"), write=True)  # document.save in its own file
        self.assertEqual(self.asked, [])

    def test_a_path_that_changed_while_the_user_was_asked_is_refused(self):
        other = self.folder("allowed/other")
        self.file(other, "a.step")
        sub = self.folder("allowed/sub")
        path = self.file(sub, "a.step")

        def swap():
            os.rename(sub, sub + "-moved")
            os.symlink(other, sub)
            return approval.CHAT

        self.answer = swap
        self.assertNotAllowed(self.read, path, "read")
        self.answer = None
        self.assertNotAllowed(self.read, path, "read")  # nothing was approved
        self.assertEqual(self.asked[-1], (os.path.join(other, "a.step"), other, False))

    def test_a_file_freecad_may_write_later_is_asked_as_a_write(self):
        self.read_only = [self.folder("allowed/library")]
        path_policy.check_later_write(os.path.join(self.allowed, "a.stl"), field="params.value")
        self.assertEqual(self.asked, [(os.path.join(self.allowed, "a.stl"), self.allowed, True)])
        for path, words in ((os.path.join(self.read_only[0], "a.stl"), "marked read-only"),
                            (os.path.join(self.outside, "a.stl"), "is outside the folders")):
            with self.assertRaises(ToolError) as cm:
                path_policy.check_later_write(path, field="params.value")
            self.assertIn(words, cm.exception.message)
        self.assertEqual(len(self.asked), 1)


class OnceTest(AskingCase):
    def test_once_lasts_for_the_outermost_registry_call(self):
        path = os.path.join(self.allowed, "a.step")
        with context.registry_call():
            self.write(path)
            with context.registry_call():
                self.write(os.path.join(self.allowed, "b.step"))
            self.write(path)
            self.assertEqual(len(self.asked), 1)
        with context.registry_call():
            self.write(path)
        self.assertEqual(len(self.asked), 2)

    def test_once_ends_with_a_call_that_fails(self):
        path = os.path.join(self.allowed, "a.step")
        registry = Registry()

        def tool(params):
            self.write(path)
            raise ValueError("boom")

        registry.register("fail", "", {"type": "object"}, tool)
        for _ in range(2):
            with self.assertRaises(ToolError):
                registry.call("fail", {})
        self.assertEqual(len(self.asked), 2)

    def test_once_is_for_that_folder_and_use(self):
        below = self.folder("allowed/sub")
        with context.registry_call():
            self.read(self.file(self.allowed, "a.step"))
            self.write(os.path.join(self.allowed, "a.step"))
            self.read(self.file(below, "a.step"))
        self.assertEqual([(folder, write) for _, folder, write in self.asked],
                         [(self.allowed, False), (self.allowed, True), (below, False)])

    def test_allowing_a_write_once_allows_reading_there_too(self):
        with context.registry_call():
            self.write(os.path.join(self.allowed, "a.step"))
            self.read(self.file(self.allowed, "b.step"))
        self.assertEqual(len(self.asked), 1)


class ChatTest(AskingCase):
    def setUp(self):
        super().setUp()
        self.answer = approval.CHAT
        self.below = self.folder("allowed/sub")

    def test_the_folder_and_its_subfolders_are_allowed_for_the_chat(self):
        with context.registry_call():
            self.write(os.path.join(self.allowed, "a.step"))
        with context.registry_call():
            self.write(os.path.join(self.below, "a.step"))
            self.read(self.file(self.below, "b.step"))
        self.assertEqual(len(self.asked), 1)

    def test_reading_does_not_allow_writing_nor_a_subfolder_the_one_above(self):
        self.read(self.file(self.below, "a.step"))
        self.write(os.path.join(self.below, "a.step"))
        self.read(self.file(self.allowed, "a.step"))
        self.assertEqual([(folder, write) for _, folder, write in self.asked],
                         [(self.below, False), (self.below, True), (self.allowed, False)])

    def test_it_ends_when_the_session_folder_is_set_again_or_cleared_or_the_bridge_stops(self):
        path = os.path.join(self.allowed, "a.step")
        self.preferences = [self.allowed]
        for count, end in enumerate((lambda: path_policy.set_session_folder(self.allowed),
                                     lambda: path_policy.set_session_folder(None),
                                     path_policy.end_approvals), 1):
            self.write(path)
            self.write(path)
            self.assertEqual(len(self.asked), count)
            end()
        self.write(path)
        self.assertEqual(len(self.asked), 4)

    def test_a_chat_that_ends_while_the_user_is_asked_gets_nothing(self):
        path = os.path.join(self.allowed, "a.step")
        for answer in (approval.ONCE, approval.CHAT):
            def end():
                path_policy.set_session_folder(None)  # its agent exited: the next chat starts in the same folder
                path_policy.set_session_folder(self.allowed)
                return answer

            self.answer = end
            with context.registry_call():
                self.assertNotAllowed(self.write, path, "write")
        self.answer = None
        self.assertNotAllowed(self.write, path, "write")

    def test_the_end_of_a_chat_closes_the_dialog(self):
        with mock.patch.object(approval, "close") as close:
            path_policy.set_session_folder(None)
        close.assert_called_once_with()

    def test_a_link_swapped_later_does_not_inherit_the_approval(self):
        library = self.folder("allowed-too")
        self.preferences = [library]
        link = os.path.join(self.root, "link")
        os.symlink(self.below, link)
        self.write(os.path.join(link, "a.step"))
        os.unlink(link)
        os.symlink(library, link)
        self.write(os.path.join(link, "a.step"))
        self.assertEqual([folder for _, folder, _ in self.asked], [self.below, library])


class AskFunctionTest(unittest.TestCase):
    """``approval.ask`` around its dialog: when it is not shown, and when its answer comes too late."""

    def setUp(self):
        self.gone, self.now, self.shown = False, 1000.0, []

        def show(*args):
            self.shown.append(args)
            return self.show()

        self.show = lambda: approval.ONCE
        for patcher in (mock.patch.object(approval, "_show", show),
                        mock.patch.object(approval, "_client_gone", lambda: self.gone),
                        mock.patch.object(approval, "time", types.SimpleNamespace(monotonic=lambda: self.now))):
            patcher.start()
            self.addCleanup(patcher.stop)

    def ask(self, started=1000.0):
        return approval.ask("/a/b", "/a", False, started)

    def test_the_answer_of_the_dialog(self):
        self.assertEqual(self.ask(), approval.ONCE)
        self.assertEqual(self.shown[0][:3], ("/a/b", "/a", False))

    def test_it_ends_before_the_mcp_server_gives_the_call_up(self):
        sys.path.insert(0, os.path.join(REPO, "mcp"))
        self.addCleanup(sys.path.remove, os.path.join(REPO, "mcp"))
        import maxfcagent_mcp

        self.assertLess(approval.ASK_SECONDS, maxfcagent_mcp.CALL_TIMEOUT)

    def test_the_time_counts_from_the_start_of_the_call(self):
        self.assertIsNone(self.ask(started=1000.0 - approval.ASK_SECONDS))
        self.assertEqual(self.shown, [], "no time left: not even shown")

        def late():
            self.now += approval.ASK_SECONDS
            return approval.CHAT

        self.show = late
        self.assertIsNone(self.ask())

    def test_a_client_that_left_is_not_asked_for(self):
        self.gone = True
        self.assertIsNone(self.ask())
        self.assertEqual(self.shown, [])

    def test_a_client_that_leaves_while_asking_gets_a_refusal(self):
        def leave():
            self.gone = True
            return approval.ONCE

        self.show = leave
        self.assertIsNone(self.ask())


class VisibleTest(unittest.TestCase):
    def test_control_and_direction_characters_are_shown_as_their_code(self):
        self.assertEqual(approval.visible("/a\nb\x1b‮gpj. \ud800/ñ 日本"),
                         "/a\\x0ab\\x1b\\u202egpj.\\u2028\\ud800/ñ 日本")


if __name__ == "__main__":
    unittest.main()
