# SPDX-License-Identifier: LGPL-3.0-only
"""cam.post_list, cam.post and cam.export_template (wave 4, T8, S4: files only, bundled posts only)."""

import builtins
import gc
import importlib
import json
import os
import re
import shutil
import socket
# Audited: imported to replace Popen with one that fails, it runs nothing (added nosec B404)
import subprocess  # nosec B404
import sys
import tempfile
import unittest
import webbrowser
from unittest import mock

import FreeCAD as App

from freecad.maxfcagent import approval
from freecad.maxfcagent.tools import cam_common, cam_post

from _cam_support import CamTestCase
from _support import outside_folder

_PLANTED = '''import FreeCAD
FreeCAD.maxfc_planted_post = True
class Grbl:
    def __init__(self, job):
        FreeCAD.maxfc_planted_post = True
    def export(self):
        return [("planted", "G1 X999\\n")]
def export(objectslist, filename, argstring):
    return "G1 X999\\n"
'''


def absolute(path, dir_fd=None):
    """``path`` as an absolute path: a name opened relative to a folder (safe_write.open_folder) joined to it."""
    return str(path) if dir_fd is None else os.path.join(os.readlink("/proc/self/fd/%d" % dir_fd), path)


class CamPostCase(CamTestCase):
    def setUp(self):
        super().setUp()
        self.op = cam_common.create_operation(self.job, "Profile", "test", "")
        self.out = tempfile.mkdtemp(prefix="maxfcagent-cam-post-")
        self.addCleanup(shutil.rmtree, self.out, True)

    def file(self, name):
        return os.path.join(self.out, name)

    def post(self, name, filename="out.nc", **params):
        return self.call("cam.post", dict({"post": name, "path": self.file(filename)}, **params))

    def read(self, filename="out.nc"):
        with open(self.file(filename), encoding="utf-8") as handle:
            return handle.read()


class PostListTest(CamPostCase):
    def test_lists_every_bundled_post_with_its_status(self):
        before = self.snapshot()
        result = self.call("cam.post_list", {})
        posts = {p["name"]: p for p in result["posts"]}
        scripts = os.path.join(os.path.dirname(cam_common.cam_module("Path.Post.Processor").__file__), "scripts")
        bundled = sorted(f[:-8] for f in os.listdir(scripts) if f.endswith("_post.py"))
        self.assertEqual(sorted(posts), bundled)
        for name, word in (("smoothie", "network"), ("dxf", "own file"), ("snapmaker_legacy", "SystemExit"),
                           ("fablin_legacy", "dialog"), ("nccad_legacy", "no G-code")):  # fmt: skip
            self.assertEqual(posts[name]["status"], "refused", name)
            self.assertIn(word, posts[name]["reason"])
        for name in ("grbl", "linuxcnc", "grbl_legacy", "svg", "fanuc"):
            self.assertEqual(posts[name]["status"], "allowed", name)
        self.assertIn("--no-comments", result["allowed_args"])
        self.assertEqual(self.snapshot(), before)

    def test_found_by_search(self):
        self.assertEqual(self.reg.find("cam post processor gcode file", 1)[0]["id"], "cam.post")
        self.assertEqual(self.reg.find("cam job template json", 1)[0]["id"], "cam.export_template")
        self.assertEqual(self.reg.find("cam post processors allowed refused", 1)[0]["id"], "cam.post_list")


class PostTest(CamPostCase):
    def test_every_allowed_post_writes_one_file_without_network_process_or_browser(self):
        calls = []

        def deny(name):
            def refuse(*args, **kwargs):
                calls.append(name)
                raise OSError("denied " + name)

            return refuse

        patches = [mock.patch.object(socket, "socket", deny("socket")),
                   mock.patch.object(socket, "create_connection", deny("create_connection")),
                   mock.patch.object(subprocess, "Popen", deny("Popen")), mock.patch.object(os, "system", deny("system")),
                   mock.patch.object(webbrowser, "open", deny("webbrowser")),
                   mock.patch.object(webbrowser, "open_new_tab", deny("webbrowser"))]  # fmt: skip
        # A legacy post opens the filename it is handed unless it is "-" (philips, fablin, rml...); 26.3's
        # WrapperPost hands it "-". The Job's own output file, absolute and elsewhere, must stay untouched too.
        watched = tempfile.mkdtemp(prefix="maxfcagent-cam-watched-")
        self.addCleanup(shutil.rmtree, watched, True)
        self.job.PostProcessorOutputFile = os.path.join(watched, "job_output.nc")
        writes, real_open, real_os_open = [], builtins.open, os.open
        modify = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

        def spy_open(file, mode="r", *args, **kwargs):
            if set(mode) & set("wax+"):
                writes.append(str(file))
            return real_open(file, mode, *args, **kwargs)

        def spy_os_open(path, flags, *args, **kwargs):
            if flags & modify:
                writes.append(absolute(path, kwargs.get("dir_fd")))
            return real_os_open(path, flags, *args, **kwargs)

        patches += [mock.patch.object(builtins, "open", spy_open), mock.patch.object(os, "open", spy_os_open)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        posts = [p["name"] for p in self.call("cam.post_list", {})["posts"] if p["status"] == "allowed"]
        self.assertGreater(len(posts), 25)
        self.assertIn("philips_legacy", posts)
        # The operation's cutting moves: a post must emit one of their X values (mm, or inch for an inch post).
        xs = {round(c.Parameters["X"], 3) for c in self.op.Path.Commands if c.Name in ("G1", "G01") and "X" in c.Parameters}
        self.assertTrue(xs - {0.0})
        cwd, before = os.getcwd(), self.snapshot()[0]
        for name in posts:
            with self.subTest(post=name):
                filename = name + (".svg" if name == "svg" else ".nc")
                result = self.post(name, filename)
                text = self.read(filename)
                self.assertEqual(result["files"], [{"path": self.file(filename), "section": result["files"][0]["section"],
                                                    "bytes": len(text.encode("utf-8"))}])  # fmt: skip
                if name == "svg":
                    self.assertIn("<svg", text)
                    numbers = {float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", " ".join(re.findall(r'\bd="([^"]*)"', text)))}
                else:
                    self.assertRegex(text, r"(?m)(^|\s)G0*1(?!\d)", "no G1 cutting move")
                    numbers = {float(n) for n in re.findall(r"X\s*([-+]?\d*\.?\d+)", text)}
                hit = [x for x in xs - {0.0} if any(abs(n - x) < 0.01 or abs(n - x / 25.4) < 0.001 for n in numbers)]
                self.assertTrue(hit, "none of the profile's X values %s in the output" % sorted(xs))
        self.assertTrue(writes)  # the spies see cam.post's own temp files in self.out
        self.assertEqual((calls, [w for w in writes if not w.startswith(self.out)], os.listdir(watched)), ([], [], []))
        self.assertEqual(os.getcwd(), cwd)
        self.assertEqual(sorted(os.listdir(self.out)), sorted(p + (".svg" if p == "svg" else ".nc") for p in posts))
        self.assertEqual(self.snapshot()[0], before)  # objects; each call is one (empty) undo step
        self.assertEqual(self.job.PostProcessorArgs, "")

    def test_refused_posts_and_unknown_names_write_nothing(self):
        for name, code, words in (("smoothie", "invalid_params", ["network"]), ("dxf", "invalid_params", ["own file"]),
                                  ("snapmaker_legacy", "invalid_params", ["SystemExit"]),
                                  ("grbll", "bad_reference", ["grbl"]), ("../grbl", "bad_reference", [])):  # fmt: skip
            with self.subTest(post=name):
                self.assertUnchanged("cam.post", {"post": name, "path": self.file("x.nc")}, code, "params.post", words)
        self.assertEqual(os.listdir(self.out), [])

    def test_a_user_post_with_the_same_name_does_not_win(self):
        planted = tempfile.mkdtemp(prefix="maxfcagent-macro-")
        self.addCleanup(shutil.rmtree, planted, True)
        for name in ("grbl_post.py", "linuxcnc_legacy_post.py"):
            with open(os.path.join(planted, name), "w", encoding="utf-8") as handle:
                handle.write(_PLANTED.replace("Grbl", "Linuxcnc_Legacy") if "linuxcnc" in name else _PLANTED)
        prefs = cam_common.cam_module("Path.Preferences")
        for patch in (mock.patch.object(prefs, "searchPathsPost", lambda: [planted]),
                      mock.patch.object(prefs, "macroFilePath", lambda: planted),
                      mock.patch.object(sys, "path", [planted] + sys.path)):  # fmt: skip
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(lambda: App.__dict__.pop("maxfc_planted_post", None))
        for name in ("grbl", "linuxcnc_legacy"):
            with self.subTest(post=name):
                self.post(name, name + ".nc")
                self.assertNotIn("X999", self.read(name + ".nc"))
                self.assertFalse(hasattr(App, "maxfc_planted_post"))

    def test_no_post_in_the_user_post_or_macro_dir_runs_for_any_allowed_post(self):
        # 26.3 searches the user's post directory and Macro directory before the bundled scripts (searchPathsPost,
        # classifyPostProcessor, PostProcessorFactory). Plant a post under every bundled name there.
        planted = tempfile.mkdtemp(prefix="maxfcagent-macro-")
        self.addCleanup(shutil.rmtree, planted, True)
        marker = os.path.join(planted, "ran")
        code = ("open(%r, 'a').write(__name__ + '\\n')\nPOST_TYPE = 'legacy'\n"
                "def export(objectslist, filename, argstring):\n    return 'G1 X999\\n'\n" % marker)
        for name in cam_post._bundled():
            with open(os.path.join(planted, name + "_post.py"), "w", encoding="utf-8") as handle:
                handle.write(code)
        prefs = cam_common.cam_module("Path.Preferences")
        for patch in (mock.patch.object(prefs, "defaultFilePath", lambda: planted),
                      mock.patch.object(prefs, "macroFilePath", lambda: planted),
                      mock.patch.object(sys, "path", [planted] + sys.path)):  # fmt: skip
            patch.start()
            self.addCleanup(patch.stop)
        self.assertEqual(prefs.searchPathsPost()[0], planted)
        posts = [p["name"] for p in self.call("cam.post_list", {})["posts"] if p["status"] == "allowed"]
        for name in posts:
            with self.subTest(post=name):
                self.post(name, name + (".svg" if name == "svg" else ".nc"))
                if os.path.exists(marker):
                    with open(marker, encoding="utf-8") as handle:
                        self.fail("a planted post ran: %s" % handle.read())
        # Control: 26.3's own lookup does reach the planted post.
        cam_common.cam_module("Path.Post.Processor").PostProcessorFactory.get_post_processor(self.job, "grbl")
        self.assertTrue(os.path.exists(marker))

    def test_network_and_unlisted_args_are_refused(self):
        for args, words in ((["--ip-addr=192.168.1.10"], ["network"]), (["--host", "x"], ["network"]),
                            (["--port=115"], ["network"]), (["--show-editor"], ["not allowed"]),
                            (["--output_all_arguments"], ["not allowed"]), (["--precision=x"], ["0 to 8"]),
                            (["--tlo"], ["grbl", "--no-comments"])):  # fmt: skip
            with self.subTest(args=args):
                self.assertUnchanged("cam.post", {"post": "grbl", "path": self.file("x.nc"), "args": args},
                                     "invalid_params", "params.args[0]", words)  # fmt: skip
        self.assertEqual(os.listdir(self.out), [])

    def test_repeated_or_contradictory_args_are_refused(self):
        for args in (["--metric", "--inches"], ["--inches", "--metric"], ["--comments", "--no-comments"],
                     ["--precision=1", "--precision=5"], ["--metric", "--metric"]):
            with self.subTest(args=args):
                self.assertUnchanged("cam.post", {"post": "grbl", "path": self.file("x.nc"), "args": args},
                                     "invalid_params", "params.args[1]")
        self.assertEqual(os.listdir(self.out), [])

    def test_no_editor_dialog_when_the_gui_is_up(self):
        utils = cam_common.cam_module("Path.Post.Utils")
        dialog, editor = mock.MagicMock(), mock.MagicMock(side_effect=lambda gcode: gcode)
        posts = [p["name"] for p in self.call("cam.post_list", {})["posts"] if p["status"] == "allowed"]
        with mock.patch.object(App, "GuiUp", 1), mock.patch.object(utils, "GCodeEditorDialog", dialog, create=True), \
                mock.patch.object(utils, "editor", editor), \
                mock.patch.object(approval, "ask", return_value=approval.ONCE) as ask:  # fmt: skip
            for name in posts:
                with self.subTest(post=name):
                    self.post(name, name + (".svg" if name == "svg" else ".nc"))
        self.assertEqual((dialog.call_count, editor.call_count), (0, 0))
        self.assertEqual([call.args[1:3] for call in ask.call_args_list],
                         [(os.path.realpath(self.out), True)] * len(posts))

    def test_allowed_args_change_the_output_and_the_editor_stays_closed(self):
        plain = self.post("linuxcnc_legacy", "plain.nc")
        self.assertEqual(plain["args"], "--no-show-editor")
        result = self.post("linuxcnc_legacy", "bare.nc", args=["--no-comments", "--no-header", "--precision=2"])
        self.assertEqual(result["args"], "--no-show-editor --no-comments --no-header --precision=2")
        self.assertIn("(", self.read("plain.nc"))
        self.assertNotIn("(", self.read("bare.nc"))
        self.assertEqual(self.post("svg", "o.svg")["args"], "")

    def test_path_rules(self):
        open(self.file("old.nc"), "w").close()
        for path, words in (("out.nc", ["absolute"]), (self.file("out.svg"), [".nc", ".gcode"]),
                            (self.file("nope/out.nc"), ["does not exist"]), (self.file("old.nc"), ["overwrite"]),
                            (os.path.join(outside_folder(self), "out.nc"), ["is outside the folders"])):  # fmt: skip
            with self.subTest(path=path):
                self.assertUnchanged("cam.post", {"post": "grbl", "path": path}, "invalid_params", "params.path", words)
        self.call("cam.post", {"post": "grbl", "path": self.file("old.nc"), "overwrite": True})
        self.assertIn("G", self.read("old.nc"))

    def test_a_symlink_at_the_output_is_refused_and_its_target_stays_absent(self):
        elsewhere = tempfile.mkdtemp(prefix="maxfcagent-cam-elsewhere-")
        self.addCleanup(shutil.rmtree, elsewhere, True)
        os.symlink(os.path.join(elsewhere, "victim.nc"), self.file("link.nc"))
        os.symlink(os.path.join(elsewhere, "victim.json"), self.file("link.json"))
        for tool, params in (("cam.post", {"post": "grbl", "path": self.file("link.nc")}),
                             ("cam.post", {"post": "grbl", "path": self.file("link.nc"), "overwrite": True}),
                             ("cam.export_template", {"path": self.file("link.json"), "overwrite": True})):  # fmt: skip
            with self.subTest(tool=tool, params=params):
                self.assertUnchanged(tool, params, "invalid_params", "params.path", ["symbolic link"])
        self.assertEqual(os.listdir(elsewhere), [])

    def test_split_output_writes_one_file_per_section(self):
        cam_common.create_operation(self.job, "Profile", "test", "", label="Second")
        self.job.SplitOutput, self.job.OrderOutputBy = True, "Operation"
        result = self.post("grbl", "job.gcode")
        names = [os.path.basename(f["path"]) for f in result["files"]]
        self.assertEqual(len(names), 2)
        self.assertEqual(sorted(os.listdir(self.out)), sorted(names))
        for index, entry in enumerate(result["files"], 1):
            self.assertTrue(names[index - 1].startswith("job-%d-" % index) and names[index - 1].endswith(".gcode"))
            self.assertEqual(os.path.getsize(entry["path"]), entry["bytes"])
        open(os.path.join(self.out, names[1]), "w").close()
        os.remove(os.path.join(self.out, names[0]))
        self.assertUnchanged("cam.post", {"post": "grbl", "path": self.file("job.gcode")}, "invalid_params", "params.path",
                             ["overwrite"])  # fmt: skip
        self.assertEqual(os.listdir(self.out), [names[1]])  # nothing written when one name is taken

    def split_job(self, count):
        for index in range(count - 1):
            cam_common.create_operation(self.job, "Profile", "test", "", label="Op%d" % index)
        self.job.SplitOutput, self.job.OrderOutputBy = True, "Operation"
        self.doc.recompute()

    def test_split_output_needs_only_its_own_names_free_and_refuses_stale_files(self):
        self.split_job(3)
        with open(self.file("job.gcode"), "w") as handle:
            handle.write("keep")
        first = [f["path"] for f in self.post("grbl", "job.gcode")["files"]]
        self.assertEqual(len(first), 3)
        self.assertEqual(self.read("job.gcode"), "keep")
        self.doc.getObject(self.job.Operations.Group[2].Name).Active = False
        self.doc.recompute()
        listing = sorted(os.listdir(self.out))
        err = self.assertUnchanged("cam.post", {"post": "grbl", "path": self.file("job.gcode"), "overwrite": True},
                                   "invalid_params", "params.path", ["earlier run", os.path.basename(first[2])])  # fmt: skip
        self.assertEqual(sorted(os.listdir(self.out)), listing, err.message)

    def test_split_output_with_one_section_uses_the_split_names_and_refuses_stale_files(self):
        self.split_job(1)
        with open(self.file("job.gcode"), "w") as handle:
            handle.write("keep")
        result = self.post("grbl", "job.gcode")
        (name,) = [os.path.basename(f["path"]) for f in result["files"]]
        self.assertTrue(name.startswith("job-1-") and name.endswith(".gcode"), name)
        self.assertEqual((self.read("job.gcode"), sorted(os.listdir(self.out))), ("keep", sorted(["job.gcode", name])))
        open(self.file("job-2-old.gcode"), "w").close()
        listing = sorted(os.listdir(self.out))
        self.assertUnchanged("cam.post", {"post": "grbl", "path": self.file("job.gcode"), "overwrite": True},
                             "invalid_params", "params.path", ["earlier run", "job-2-old.gcode"])  # fmt: skip
        self.assertEqual(sorted(os.listdir(self.out)), listing)

    def test_a_failure_while_placing_overwritten_files_names_the_replaced_ones(self):
        self.split_job(2)
        first = [f["path"] for f in self.post("grbl", "job.gcode")["files"]]
        for path in first:
            with open(path, "w") as handle:
                handle.write("old")
        real_replace = os.replace

        def replace(src, dst, **kwargs):
            if absolute(dst, kwargs.get("dst_dir_fd")) == first[1]:
                raise OSError(5, "Input/output error")
            return real_replace(src, dst, **kwargs)

        with mock.patch.object(os, "replace", replace):
            err = self.assertUnchanged("cam.post", {"post": "grbl", "path": self.file("job.gcode"), "overwrite": True},
                                       "execution_error")  # fmt: skip
        self.assertIn("Input/output error", err.message)
        self.assertIn("already replaced: %s" % first[0], err.message)
        self.assertNotIn("no output file was written", err.message)
        self.assertIn(first[1], err.message.split("already replaced")[1])  # and which one kept its old program
        with open(first[0]) as one, open(first[1]) as two:
            self.assertEqual((one.read() != "old", two.read()), (True, "old"))
        self.assertEqual(sorted(os.listdir(self.out)), sorted(os.path.basename(p) for p in first))  # no temp file

    def test_a_failed_split_write_leaves_no_file_of_this_call(self):
        self.split_job(2)
        real_open, real_os_open, seen = open, os.open, []

        def failing(opener):
            def call(path, *args, **kwargs):
                directory = opener is real_os_open and args[0] & os.O_DIRECTORY  # the output folder, not a file
                if absolute(path, kwargs.get("dir_fd")).startswith(self.out) and not directory:
                    seen.append(path)
                    if len(seen) == 2:
                        raise OSError(28, "No space left on device")
                return opener(path, *args, **kwargs)

            return call

        with mock.patch("builtins.open", failing(real_open)), mock.patch.object(os, "open", failing(real_os_open)):
            err = self.assertUnchanged("cam.post", {"post": "grbl", "path": self.file("job.gcode")}, "execution_error")
        self.assertIn("No space left", err.message)
        self.assertEqual((len(seen), os.listdir(self.out)), (2, []))

    def test_a_write_that_fails_after_opening_leaves_every_target_as_it_was(self):
        old = self.file("job.nc")
        with open(old, "w") as handle:
            handle.write("G0 X1 (previous program)\n")
        for params in ({"post": "grbl", "path": self.file("new.nc")},
                       {"post": "grbl", "path": old, "overwrite": True}):  # fmt: skip
            with self.subTest(path=params["path"]):
                with mock.patch.object(os, "fsync", side_effect=OSError(28, "No space left on device")):
                    err = self.assertUnchanged("cam.post", params, "execution_error")
                self.assertIn("No space left", err.message)
                self.assertEqual(os.listdir(self.out), ["job.nc"])
                with open(old) as handle:
                    self.assertEqual(handle.read(), "G0 X1 (previous program)\n")

    def test_an_operation_that_is_not_up_to_date_is_refused(self):
        self.op.touch()
        self.assertUnchanged("cam.post", {"post": "grbl", "path": self.file("x.nc")}, "invalid_params", "params.job",
                             [self.op.Name, "Touched", "recompute"])  # fmt: skip
        self.assertEqual(os.listdir(self.out), [])

    def test_nothing_to_post_and_unsafe_job_settings_are_refused(self):
        self.job.PostProcessorPropertyOverrides = json.dumps({"remote_post": True})
        self.assertUnchanged("cam.post", {"post": "grbl", "path": self.file("x.nc")}, "invalid_params", "params.job",
                             ["PostProcessorPropertyOverrides"])  # fmt: skip
        self.job.PostProcessorPropertyOverrides = "{}"
        self.job.Machine = "Mill"  # a loaded document's; no tool sets it
        self.assertUnchanged("cam.post", {"post": "grbl", "path": self.file("x.nc")}, "invalid_params", "params.job",
                             ["Machine", "Mill"])  # fmt: skip
        self.job.Machine = ""
        self.op.Active = False
        self.doc.recompute()
        self.assertUnchanged("cam.post", {"post": "grbl", "path": self.file("x.nc")}, "invalid_params", "params.job",
                             ["no active operation"])  # fmt: skip
        self.assertEqual(os.listdir(self.out), [])

    def test_guards_catch_own_files_and_system_exit(self):
        cwd = os.getcwd()
        with mock.patch.object(cam_post, "_REFUSED", {}), mock.patch.object(cam_post, "_REVIEWED",
                                                                            cam_post._REVIEWED | {"dxf", "snapmaker_legacy"}):  # fmt: skip
            err = self.assertUnchanged("cam.post", {"post": "dxf", "path": self.file("x.nc")}, "execution_error")
            self.assertIn("changed the document (", err.message)  # its Wire objects; then its own file '-'
            self.assertIn("added MaxFCAgentTest#Wire", err.message)
            err = self.assertUnchanged("cam.post", {"post": "snapmaker_legacy", "path": self.file("x.nc")},
                                       "execution_error")  # fmt: skip
            self.assertIn("SystemExit", err.message)
        self.assertEqual((os.getcwd(), os.listdir(self.out)), (cwd, []))
        self.assertFalse(os.path.exists(os.path.join(cwd, "-")))


_FAKE = '''import os, shutil, subprocess, threading
import FreeCAD
{module}
class Fake:
    tooltipArgs = ""
    def __init__(self, job):
        self.job = job
    def export(self):
        {body}
        return [("main", "G0 X0 Y0\\nG1 X10 Y0 F100\\n")]
'''


class PostGuardTest(CamPostCase):
    """S3 (odd/tasks/small-followups-2.md): while a post runs it may not change the document or write a file."""

    def fake(self, body, module=""):
        scripts = tempfile.mkdtemp(prefix="maxfcagent-fake-posts-")
        self.addCleanup(shutil.rmtree, scripts, True)
        with open(os.path.join(scripts, "fake_post.py"), "w", encoding="utf-8") as handle:
            handle.write(_FAKE.format(body=body, module=module))
        for patch in (mock.patch.object(cam_post, "_scripts_dir", lambda: scripts),
                      mock.patch.object(cam_post, "_REVIEWED", cam_post._REVIEWED | {"fake"})):  # fmt: skip
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_post_that_changes_the_document_is_refused_and_rolled_back(self):
        model = self.doc.getObject(self.model)
        placement, label = model.Placement.copy(), model.Label
        model.addProperty("App::PropertyString", "Mine")
        for index, (body, words) in enumerate((
            ('self.job.Document.getObject(%r).Label = "Hacked"' % self.model, [self.model, "Label"]),
            ("self.job.Document.getObject(%r).Placement = FreeCAD.Placement(FreeCAD.Vector(5, 0, 0), "
             "FreeCAD.Rotation())" % self.model, [self.model, "Placement"]),
            ('self.job.Document.addObject("App::FeaturePython", "Planted")', ["Planted", "added"]),
            ("self.job.Document.removeObject(self.job.Operations.Group[0].Name)", [self.op.Name, "removed"]),
            ('self.job.Document.getObject(%r).addProperty("App::PropertyString", "Planted")' % self.model,
             ["added property MaxFCAgentTest#%s.Planted" % self.model]),
            ('self.job.Document.getObject(%r).removeProperty("Mine")' % self.model,
             ["removed property MaxFCAgentTest#%s.Mine" % self.model]),
        )):  # fmt: skip
            with self.subTest(body=body):
                self.fake(body)
                params = {"post": "fake", "path": self.file("x%d.nc" % index)}
                err = self.assertUnchanged("cam.post", params, "execution_error",
                                           words=["changed the document"] + words)  # fmt: skip
                self.assertIn("rolled back", err.message)
                self.assertIn("recompute the document before posting again", err.message)
                self.assertNotIn("cannot undo", err.message)
                self.assertEqual((model.Label, model.Placement.isSame(placement, 1e-12)), (label, True))
                self.assertEqual(("Planted" in model.PropertiesList, "Mine" in model.PropertiesList), (False, True))
                self.doc.recompute()  # a rolled-back change can leave objects Touched
                self.assertIsNotNone(self.doc.getObject(self.op.Name))
                self.assertEqual(os.listdir(self.out), [])

    def test_changes_the_rollback_cannot_undo_are_named_and_stay(self):
        model, doc = self.doc.getObject(self.model), "self.job.Document"
        saved = os.path.join(self.out, "saved")
        os.mkdir(saved)
        part = "MaxFCAgentTest#%s" % self.model
        for body, named in (
            ('%s.getObject(%r).Label = "Hacked"; %s.commitTransaction()' % (doc, self.model, doc),
             ["committed a transaction in MaxFCAgentTest"]),
            ('%s.Label = "Renamed"' % doc, ["document MaxFCAgentTest.Label"]),
            ('%s.Label = "Renamed"; %s.getObject(%r).Label = "Hacked"; %s.commitTransaction()' % (doc, doc, self.model,
             doc), ["committed a transaction in MaxFCAgentTest", "document MaxFCAgentTest.Label"]),
            ('%s.getObject(%r).setEditorMode("Label", 2)' % (doc, self.model), ["%s.Label editor mode" % part]),
            ('%s.getObject(%r).addExtension("App::GroupExtensionPython")' % (doc, self.model),
             ["added extension App::GroupExtensionPython to %s" % part]),
            ("%s.saveAs(%r)" % (doc, os.path.join(saved, "copy.FCStd")),
             ["saved MaxFCAgentTest to %r" % os.path.join(saved, "copy.FCStd")]),
        ):  # fmt: skip
            with self.subTest(body=body):
                self.fake(body)
                undo = self.doc.UndoCount
                try:
                    self.check_kept(body, named, undo)
                finally:
                    model.Label, self.doc.Label = "Part", "MaxFCAgentTest"
                    model.setEditorMode("Label", 0)
                    self.doc.recompute()

    def check_kept(self, body, named, undo):
        model, saved = self.doc.getObject(self.model), os.path.join(self.out, "saved")
        err = self.call_error("cam.post", {"post": "fake", "path": self.file("x.nc")})
        self.assertEqual(err.code, "execution_error", err.message)
        for word in ["changed the document", "nothing was written", "cannot undo", "may keep", "use undo",
                     "recompute"] + named:  # fmt: skip
            self.assertIn(word, err.message)
        self.assertNotIn("rolled back", err.message)
        self.assertNotIn("x.nc", os.listdir(self.out))
        # What the message warns about is what stays.
        if "commitTransaction" in body:
            self.assertEqual((model.Label, self.doc.UndoCount), ("Hacked", undo + 1))
        if "Renamed" in body:
            self.assertEqual(self.doc.Label, "Renamed")
        if "setEditorMode" in body:
            self.assertEqual(model.getEditorMode("Label"), ["Hidden"])
        if "addExtension" in body:
            self.assertTrue(model.hasExtension("App::GroupExtension"))
        if "saveAs" in body:
            self.assertEqual(os.listdir(saved), ["copy.FCStd"])  # C++ writes it; it is only detected

    def test_after_a_rolled_back_change_the_document_needs_a_recompute(self):
        self.fake("self.job.Operations.Group[0].StepDown = 1.5")
        err = self.assertUnchanged("cam.post", {"post": "fake", "path": self.file("x.nc")}, "execution_error",
                                   words=["rolled back", "recompute the document before posting again"])  # fmt: skip
        self.assertIn("Touched", self.op.State, err.message)
        self.fake("pass")
        self.assertUnchanged("cam.post", {"post": "fake", "path": self.file("x.nc")}, "invalid_params", "params.job",
                             [self.op.Name, "Touched", "recompute"])  # fmt: skip
        self.doc.recompute()
        self.post("fake", "x.nc")
        self.assertEqual(os.listdir(self.out), ["x.nc"])

    def isolate_module(self):
        """After the test, cam_post is again the module every other test uses: its dict, its sys.modules entry, the
        package attribute, and the one audit hook pointing at its ``_audit``."""
        package, saved = sys.modules["freecad.maxfcagent.tools"], dict(vars(cam_post))

        def restore():
            sys.modules[cam_post.__name__] = package.cam_post = cam_post
            vars(cam_post).clear()
            vars(cam_post).update(saved)
            cam_post._install_hook()

        self.addCleanup(restore)

    def reimport(self):
        """Drop cam_post from sys.modules and import it again: a new module object."""
        del sys.modules[cam_post.__name__]
        return importlib.import_module(cam_post.__name__)

    def check_an_old_post_stays_guarded(self, fresh):
        """``fresh()`` loads cam_post again; the registry built before still holds the old ``post``."""
        target = os.path.join(self.out, "planted.nc")
        self.isolate_module()
        self.fake("open(%r, 'w').close()" % target)
        self.assertUnchanged("cam.post", {"post": "fake", "path": self.file("x.nc")}, "execution_error")
        real, added = sys.addaudithook, []
        with mock.patch.object(sys, "addaudithook", lambda hook: (added.append(hook), real(hook))):
            new = fresh()
            with new._PostGuard(self.doc):  # the new module guards a post: the one hook now calls its _audit
                pass
            self.fake("open(%r, 'w').close()" % target)
            err = self.assertUnchanged("cam.post", {"post": "fake", "path": self.file("x.nc")}, "execution_error",
                                       words=["blocked", target])  # fmt: skip
        self.assertEqual((added, os.listdir(self.out)), ([], []), err.message)
        return new

    def test_a_reloaded_module_keeps_one_audit_hook_and_guards_an_old_post(self):
        self.assertIs(self.check_an_old_post_stays_guarded(lambda: importlib.reload(cam_post)), cam_post)

    def test_a_reimported_module_keeps_one_audit_hook_and_guards_an_old_post(self):
        self.assertIsNot(self.check_an_old_post_stays_guarded(self.reimport), cam_post)

    def test_the_guard_slot_is_shared_by_every_loaded_module(self):
        # R3-003: the one hook calls the _audit of whichever module installed it last; an old module's guard
        # must still see the post's writes.
        self.isolate_module()
        target = os.path.join(self.out, "planted.nc")
        with cam_post._PostGuard(self.doc) as guard:
            self.reimport()._install_hook()
            with self.assertRaises(PermissionError):
                open(target, "w").close()
        self.assertEqual((guard.blocked, os.listdir(self.out)), (["open %r for writing" % target], []))

    def test_the_module_is_restored_after_a_reload_or_reimport(self):
        # R3-007: the reload tests leave cam_post as the module every later test uses.
        names = ("test_a_reloaded_module_keeps_one_audit_hook_and_guards_an_old_post",
                 "test_a_reimported_module_keeps_one_audit_hook_and_guards_an_old_post")  # fmt: skip
        before, guard_class = dict(vars(cam_post)), cam_post._PostGuard
        for name in names:
            with self.subTest(test=name):
                result = unittest.TestResult()
                type(self)(name).run(result)
                self.assertEqual((result.errors, result.failures), ([], []))
                self.assertIs(sys.modules[cam_post.__name__], cam_post)
                self.assertIs(sys.modules["freecad.maxfcagent.tools"].cam_post, cam_post)
                self.assertEqual(vars(cam_post), before)
                self.assertIs(cam_post._PostGuard, guard_class)
                self.assertIs(getattr(sys, cam_post._HOOK).audit, cam_post._audit)

    def test_a_violation_before_an_argument_or_load_error_is_reported_first(self):
        # R1-001: the post's module code runs before the arguments are checked against it and can fail to load.
        model, doc = self.doc.getObject(self.model), "FreeCAD.getDocument(%r)" % self.doc.Name
        target, saved = os.path.join(self.out, "planted.nc"), os.path.join(self.out, "copy.FCStd")
        commit = "%s.getObject(%r).Label = 'Hacked'\n%s.commitTransaction()" % (doc, self.model, doc)
        tool_error = "from freecad.maxfcagent.errors import ToolError\nraise ToolError('invalid_params', 'boom')"
        write = "try:\n    open(%r, 'w').close()\nexcept OSError:\n    pass" % target
        for module, args, words in (
            (commit, ["--metric"], ["committed a transaction in MaxFCAgentTest", "cannot undo"]),
            ("%s.saveAs(%r)" % (doc, saved), ["--metric"], ["saved MaxFCAgentTest to %r" % saved, "cannot undo"]),
            ("%s.getObject(%r).Label = 'Hacked'" % (doc, self.model), ["--metric"], ["rolled back"]),
            (write, ["--metric"], ["blocked", target]),
            (commit + "\n" + tool_error, [], ["committed a transaction in MaxFCAgentTest", "cannot undo"]),
            (write + "\n" + tool_error, [], ["blocked", target]),
        ):  # fmt: skip
            with self.subTest(module=module, args=args):
                self.fake("pass", module)
                try:
                    err = self.call_error("cam.post", {"post": "fake", "path": self.file("x.nc"), "args": args})
                finally:
                    model.Label = "Part"
                    self.doc.recompute()
                self.assertEqual(err.code, "execution_error", err.message)
                for word in ["fake", "nothing was written"] + words:
                    self.assertIn(word, err.message)
                self.assertNotIn("does not take", err.message)
                self.assertNotIn("boom", err.message)
                self.assertNotIn("x.nc", os.listdir(self.out))
                self.assertFalse(os.path.exists(target))

    def test_a_violation_before_system_exit_is_reported_first(self):
        # R3-006
        target = os.path.join(self.out, "planted.nc")
        for body, words in (
            ('self.job.Document.getObject(%r).Label = "Hacked"\n        raise SystemExit(3)' % self.model,
             ["changed the document", "rolled back"]),
            ("try:\n            open(%r, 'w').close()\n        except OSError:\n            pass\n"
             "        raise SystemExit(3)" % target, ["blocked", target]),
        ):  # fmt: skip
            with self.subTest(body=body):
                self.fake(body)
                err = self.assertUnchanged("cam.post", {"post": "fake", "path": self.file("x.nc")}, "execution_error",
                                           words=words + ["nothing was written"])  # fmt: skip
                self.assertNotIn("SystemExit", err.message)
                self.assertEqual((self.doc.getObject(self.model).Label, os.listdir(self.out)), ("Part", []))

    def test_the_cyclic_gc_is_off_while_a_post_runs_and_restored_after(self):
        # R3-002: a finalizer run by a cyclic collection during the guard would be blamed on the post.
        seen = []
        App.maxfc_gc_seen = seen
        self.addCleanup(lambda: App.__dict__.pop("maxfc_gc_seen", None))
        record = "import gc; FreeCAD.maxfc_gc_seen.append(gc.isenabled())"
        model = 'self.job.Document.getObject(%r).Label = "Hacked"' % self.model
        for body, args, code in (
            (record, [], None), (record + "; raise RuntimeError('broken')", [], "execution_error"),
            (record + "; raise SystemExit(2)", [], "execution_error"), (record + "; " + model, [], "execution_error"),
            ("pass", ["--metric"], "invalid_params"),
        ):  # fmt: skip
            for enabled in (True, False):
                with self.subTest(body=body, args=args, enabled=enabled):
                    self.fake(body, record)
                    del seen[:]
                    (gc.enable if enabled else gc.disable)()
                    try:
                        params = {"post": "fake", "path": self.file("x.nc"), "args": args}
                        if code is None:
                            self.call("cam.post", params)
                            os.remove(self.file("x.nc"))
                        else:
                            self.assertEqual(self.call_error("cam.post", params).code, code)
                        self.assertEqual(gc.isenabled(), enabled)
                    finally:
                        gc.enable()
                    self.assertEqual(seen, [False] * (1 if args else 2))  # the module code, then export

    def test_a_post_that_writes_or_removes_a_file_is_blocked_and_refused(self):
        elsewhere = tempfile.mkdtemp(prefix="maxfcagent-cam-elsewhere-")
        self.addCleanup(shutil.rmtree, elsewhere, True)
        keep = os.path.join(elsewhere, "keep.txt")
        target = os.path.join(elsewhere, "planted.nc")
        swallow = "try:\n            {0}\n        except OSError:\n            pass"
        for index, (body, module) in enumerate((
            ("open(%r, 'w').write('x')" % target, ""),
            (swallow.format("open(%r, 'a').write('x')" % target), ""),
            (swallow.format("os.close(os.open(%r, os.O_WRONLY | os.O_CREAT))" % target), ""),
            (swallow.format("os.remove(%r)" % keep), ""),
            (swallow.format("os.rename(%r, %r)" % (keep, target)), ""),
            (swallow.format("os.mkdir(%r)" % target), ""),
            (swallow.format("subprocess.run(['touch', %r])" % target), ""),
            (swallow.format("threading.Thread(target=lambda: open(%r, 'w').close()).start()" % target), ""),
            ("pass", "try:\n    open(%r, 'w').close()\nexcept OSError:\n    pass" % target),
            (swallow.format("import sqlite3; sqlite3.connect(%r).execute('create table t(x)')" % target), ""),
            (swallow.format("import ctypes; ctypes.CDLL('libc.so.6').getpid()"), ""),
            (swallow.format("import ctypes; ctypes.CDLL(None).getpid()"), ""),
        )):  # fmt: skip
            with self.subTest(body=body, module=module):
                with open(keep, "w") as handle:
                    handle.write("keep")
                self.fake(body, module)
                params = {"post": "fake", "path": self.file("x%d.nc" % index)}
                err = self.assertUnchanged("cam.post", params, "execution_error",
                                           words=["blocked", "nothing was written"])  # fmt: skip
                word = "thread" if "Thread" in body else "ctypes.dl" if "ctypes" in body else elsewhere
                self.assertIn(word, err.message)
                self.assertEqual((sorted(os.listdir(elsewhere)), os.listdir(self.out)), (["keep.txt"], []))
                with open(keep) as handle:
                    self.assertEqual(handle.read(), "keep")

    def test_a_write_in_cpp_is_not_audited_but_one_in_the_working_directory_is_found(self):
        cwd = os.getcwd()
        self.fake('import Part\n        Part.makeBox(1, 1, 1).exportStep("own.step")')
        err = self.assertUnchanged("cam.post", {"post": "fake", "path": self.file("x.nc")}, "execution_error",
                                   words=["wrote its own file 'own.step'", "nothing was written"])  # fmt: skip
        self.assertEqual((os.getcwd(), os.listdir(self.out)), (cwd, []), err.message)
        self.assertFalse(os.path.exists(os.path.join(cwd, "own.step")))

    def test_every_allowed_post_writes_what_it_exports_unguarded(self):
        def untimed(text):  # a post's header may carry the time it ran
            return [line for line in text.splitlines() if not re.search(r"\d:\d\d", line)]

        posts = [p["name"] for p in self.call("cam.post_list", {})["posts"] if p["status"] == "allowed"]
        self.assertGreater(len(posts), 25)
        for name in posts:
            with self.subTest(post=name):
                filename = name + (".svg" if name == "svg" else ".nc")
                result = self.post(name, filename)
                saved = self.job.PostProcessorArgs
                self.job.PostProcessorArgs = result["args"]
                try:
                    with cam_common.bundled_posts_only():
                        sections = cam_post._load(self.job, name)[0].export()
                finally:
                    self.job.PostProcessorArgs = saved
                self.assertEqual(len(sections), 1)
                self.assertEqual(untimed(self.read(filename)), untimed(sections[0][1]))
                self.assertTrue(untimed(sections[0][1]))


class ExportTemplateTest(CamPostCase):
    def test_writes_a_template_that_cam_job_create_reads(self):
        self.call("cam.setup_sheet", {"safe_height_offset": 7, "coolant_mode": "Mist"})
        before = self.snapshot()
        path = self.file("job.json")
        result = self.call("cam.export_template", {"path": path})
        self.assertEqual(self.snapshot(), before)
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        self.assertEqual((result["path"], result["bytes"]), (path, os.path.getsize(path)))
        self.assertEqual(data["Version"], 1)
        self.assertNotIn("Machine", data)
        self.assertEqual(sorted(result["sections"]), sorted(k for k in ("Stock", "SetupSheet", "ToolController") if k in data))
        self.assertEqual(len(data["ToolController"]), 1)
        job = self.doc.getObject(self.call("cam.job_create", {"models": ["Part"], "template": path})["name"])
        self.assertEqual((job.SetupSheet.SafeHeightOffset.Value, job.SetupSheet.CoolantMode), (7, "Mist"))
        bare = self.call("cam.export_template", {"path": self.file("bare.json"), "job": self.job.Name, "stock": False,
                                                 "tool_controllers": False, "setup_sheet": False})  # fmt: skip
        self.assertEqual(bare["sections"], [])

    def test_path_rules(self):
        open(self.file("old.json"), "w").close()
        for path, words in (("job.json", ["absolute"]), (self.file("job.nc"), [".json"]),
                            (self.file("old.json"), ["overwrite"])):  # fmt: skip
            with self.subTest(path=path):
                self.assertUnchanged("cam.export_template", {"path": path}, "invalid_params", "params.path", words)
