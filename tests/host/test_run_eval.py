"""S12: tools/run_eval.py transcript parsing and summary.json on checker failures (host python, no FreeCAD, no Claude)."""

# Audited: subprocess is only for its classes and to replace run, it runs nothing; "pass" is the key of a verdict, not a
# password (added nosec B105 B404)
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess  # nosec B404
import tempfile
import unittest
from unittest import mock

if not hasattr(os, "getuid"):  # Windows
    raise unittest.SkipTest("tools/run_eval.py uses flock and a private folder in /tmp")

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
FIXTURE_RUN = os.path.join(HERE, "fixtures", "eval_run")
FIND = "mcp__maxfcagent__find_commands"
CALL = "mcp__maxfcagent__call_command"


def load():
    spec = importlib.util.spec_from_file_location("run_eval", os.path.join(REPO, "tools", "run_eval.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def completed(stdout, returncode=0, stderr=""):
    return subprocess.CompletedProcess(args=["checker"], returncode=returncode, stdout=stdout, stderr=stderr)


GOOD_VERDICT = {"part": "P1", "pass": True, "checks": [  # nosec B105
    {"name": "file", "expected": "x", "actual": "x", "pass": True}]}  # nosec B105


class CollectTest(unittest.TestCase):
    def test_mixed_transcript_skips_non_dict_lines_and_odd_shapes(self):
        summary = load().collect(FIXTURE_RUN)
        self.assertEqual(summary["model"], "claude-opus-5-5")
        self.assertEqual(summary["tools_available"], [CALL, FIND])
        self.assertEqual(summary["mcp_servers"], [{"name": "maxfcagent", "status": "connected"}])
        self.assertEqual(summary["tool_calls"], 3)
        self.assertEqual(summary["calls_by_tool"], {FIND: 1, CALL: 2})
        self.assertEqual(summary["commands"], {"partdesign.pad": 1})
        self.assertEqual(summary["errors"], 2)
        self.assertEqual(summary["errors_by_code"], {"invalid_params": 1, 'other: {"code": ["weird"]}': 1})
        self.assertEqual(summary["error_samples"], [
            {"tool": CALL, "command": "partdesign.pad", "error": '{"code": "invalid_params", "message": "bad"}'},
            {"tool": FIND, "command": None, "error": '{"code": ["weird"]}'},
        ])
        self.assertEqual(summary["result"]["total_cost_usd"], 0.51)
        self.assertEqual(summary["result"]["num_turns"], 12)
        self.assertEqual(summary["final_message"], "Plate built and saved.")
        json.dumps(summary)


class CheckerTest(unittest.TestCase):
    def setUp(self):
        self.eval = load()
        self.run_dir = tempfile.mkdtemp(prefix="maxfcagent-eval-")
        self.addCleanup(shutil.rmtree, self.run_dir, True)
        open(os.path.join(self.run_dir, "part.FCStd"), "w").close()

    def check(self, **run):
        with mock.patch.object(self.eval.subprocess, "run", **run) as fake:
            result = self.eval.run_checker("P1", self.run_dir)
        json.dumps(result)
        return result, fake

    def assertCheckerFailure(self, verdict, actual):
        self.assertEqual(verdict["part"], "P1")
        self.assertIs(verdict["pass"], False)
        self.assertEqual(verdict["checks"], [
            {"name": "checker", "expected": "one JSON verdict line", "actual": actual, "pass": False}])  # nosec B105

    def test_good_verdict_passes_through(self):
        (code, verdict), fake = self.check(return_value=completed("noise\n" + json.dumps(GOOD_VERDICT) + "\n"))
        self.assertEqual((code, verdict), (0, GOOD_VERDICT))
        cmd = fake.call_args[0][0]
        self.assertEqual(cmd[1:], [os.path.join(self.eval.REPO, "tools", "check_part.py"), "P1",
                                   os.path.join(self.run_dir, "part.FCStd")])

    def test_timeout_is_a_recorded_failure(self):
        (code, verdict), _ = self.check(side_effect=subprocess.TimeoutExpired(["checker"], 1900, output="partial"))
        self.assertIsNone(code)
        self.assertCheckerFailure(verdict, "timeout after 1900 s")
        self.assertIn("partial", verdict["checker_output"])

    def test_malformed_json_is_a_recorded_failure(self):
        (code, verdict), _ = self.check(return_value=completed('{"part": "P1", "pass": tru\n', 1))
        self.assertEqual(code, 1)
        self.assertCheckerFailure(verdict, "malformed verdict")
        self.assertIn('{"part": "P1", "pass": tru', verdict["checker_output"])

    def test_verdict_with_wrong_shape_is_a_recorded_failure(self):
        for line in ('{"part": "P1", "pass": "yes", "checks": []}', '{"part": "P1", "pass": true, "checks": "none"}',
                     '{"part": "P1", "pass": true, "checks": [1]}', '{"part": "P1", "pass": true}'):
            with self.subTest(line=line):
                (code, verdict), _ = self.check(return_value=completed(line + "\n"))
                self.assertCheckerFailure(verdict, "malformed verdict")

    def test_no_verdict_line_is_a_recorded_failure(self):
        (code, verdict), _ = self.check(return_value=completed("Traceback ...\n", 2, "boom"))
        self.assertEqual(code, 2)
        self.assertCheckerFailure(verdict, "no verdict line")
        self.assertIn("boom", verdict["checker_output"])

    def test_checker_that_cannot_start_is_a_recorded_failure(self):
        (code, verdict), _ = self.check(side_effect=FileNotFoundError(2, "No such file", "freecadcmd-locked"))
        self.assertIsNone(code)
        self.assertCheckerFailure(verdict, "could not run: FileNotFoundError: [Errno 2] No such file: "
                                           "'freecadcmd-locked'")

    def test_missing_part_file_skips_the_checker(self):
        os.remove(os.path.join(self.run_dir, "part.FCStd"))
        (code, verdict), fake = self.check(return_value=completed(""))
        fake.assert_not_called()
        self.assertIsNone(code)
        self.assertEqual(verdict["checks"][0]["name"], "file")
        self.assertIs(verdict["pass"], False)


class PromptTest(unittest.TestCase):
    def test_every_part_has_a_prompt_and_p4_is_one(self):
        with open(os.path.join(REPO, "tools", "eval_prompts.json"), encoding="utf-8") as fh:
            prompts = json.load(fh)
        self.assertEqual(sorted(prompts["parts"]), list(load().PARTS))
        self.assertIn("P4", prompts["parts"])

    def test_p4_prompt_is_the_frame_in_plain_language_with_the_shared_template(self):
        prompt = load().prompt_for("P4", "/runs/P4-x")
        with open(os.path.join(REPO, "tools", "eval_prompts.json"), encoding="utf-8") as fh:
            description = json.load(fh)["parts"]["P4"]
        self.assertTrue(prompt.startswith(description + " Dimensions in mm."), prompt)
        self.assertIn("save the document to /runs/P4-x/part.FCStd.", prompt)
        for words in ("600", "400", "40x40x3", "45°", "mitered", "bill of materials", "cut list"):
            self.assertIn(words, description)
        for tool_name in ("maxproframe", "make_", "end_miter", "bom", "sketch"):
            self.assertNotIn(tool_name, description.lower())


class RunWritesSummaryTest(unittest.TestCase):
    """run() writes summary.json whatever the checker does; Claude, the lock and FreeCAD are faked."""

    def setUp(self):
        self.eval = load()
        self.repo = tempfile.mkdtemp(prefix="maxfcagent-eval-")
        self.addCleanup(shutil.rmtree, self.repo, True)

    def fake_claude(self, run_dir, prompt, config):
        shutil.copy(os.path.join(FIXTURE_RUN, "transcript.jsonl"), os.path.join(run_dir, "transcript.jsonl"))
        open(os.path.join(run_dir, "part.FCStd"), "w").close()
        return 0, 1.25

    def run_eval(self, entry, **checker):
        patches = [
            mock.patch.object(self.eval, "REPO", self.repo),
            mock.patch.object(self.eval, "our_freecad_processes", return_value=[]),
            mock.patch.object(self.eval, "wait_for_lock", return_value=0.0),
            mock.patch.object(self.eval, "prompt_for", return_value="build P1"),
            mock.patch.object(self.eval, "run_claude", side_effect=self.fake_claude),
            mock.patch.object(self.eval.time, "sleep"),
            mock.patch.object(self.eval.subprocess, "run", **checker),
        ]
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                try:
                    result = entry()
                except Exception as exc:  # RED: the summary must exist even so
                    result = exc
        summaries = [os.path.join(root, "summary.json") for root, _dirs, files in os.walk(self.repo)
                     if "summary.json" in files]
        self.assertEqual(len(summaries), 1, "summary.json not written (run raised %r)" % (result,))
        with open(summaries[0], encoding="utf-8") as fh:
            return json.load(fh), result, out.getvalue()

    def assertRecorded(self, summary, actual, checker_exit):
        self.assertEqual(summary["part"], "P1")
        self.assertEqual(summary["checker_exit"], checker_exit)
        self.assertIs(summary["verdict"]["pass"], False)
        self.assertEqual([(c["name"], c["actual"]) for c in summary["verdict"]["checks"]], [("checker", actual)])
        self.assertEqual(summary["tool_calls"], 3)  # the transcript is still summarised
        self.assertEqual(summary["claude_exit"], 0)

    def test_summary_on_checker_timeout(self):
        summary, _, _ = self.run_eval(lambda: self.eval.run("P1"),
                                      side_effect=subprocess.TimeoutExpired(["checker"], 1900))
        self.assertRecorded(summary, "timeout after 1900 s", None)

    def test_summary_on_malformed_verdict(self):
        summary, _, _ = self.run_eval(lambda: self.eval.run("P1"), return_value=completed('{"part": "P1", "pass"\n', 1))
        self.assertRecorded(summary, "malformed verdict", 1)

    def test_main_accepts_p4_and_checks_it_as_p4(self):
        with mock.patch("sys.argv", ["run_eval.py", "P4"]):
            summary, code, _ = self.run_eval(self.eval.main, return_value=completed(
                json.dumps(dict(GOOD_VERDICT, part="P4")) + "\n"))
        self.assertEqual(code, 0)
        self.assertEqual(summary["part"], "P4")
        self.assertIs(summary["verdict"]["pass"], True)

    def test_main_reports_the_checker_failure_and_exits_1(self):
        with mock.patch("sys.argv", ["run_eval.py", "P1"]):
            summary, code, out = self.run_eval(self.eval.main,
                                               side_effect=subprocess.TimeoutExpired(["checker"], 1900))
        self.assertEqual(code, 1)
        report = json.loads(out[out.index("{\n"):])
        self.assertEqual((report["pass"], report["failing"], report["tool_calls"]), (False, ["checker"], 3))


if __name__ == "__main__":
    unittest.main()
