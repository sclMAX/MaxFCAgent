"""S8 bridge protocol core: parse, authenticate, dispatch. Host python, no FreeCAD, no sockets."""

import json
import os
import sys
import types
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent import bridge_core  # noqa: E402
from freecad.maxfcagent.bridge_core import BridgeProtocol, make_methods  # noqa: E402
from freecad.maxfcagent.errors import ToolError  # noqa: E402

TOKEN = "ab" * 32


class Recorder:
    """Method callables that record every call."""

    def __init__(self):
        self.calls = []

    def method(self, name, result=None, exc=None):
        def run(params):
            self.calls.append((name, params))
            if exc is not None:
                raise exc
            return result if result is not None else {"ran": name}

        return run


class FakeRegistry:
    def __init__(self):
        self.calls = []

    def find(self, query, limit=10):
        self.calls.append(("find", query, limit))
        return [{"id": "partdesign.pad", "doc": "Pad.", "input": {"type": "object"}}]

    def call(self, tool_id, params=None):
        self.calls.append(("call", tool_id, params))
        if tool_id == "boom":
            raise ToolError("unknown_tool", "unknown tool 'boom'", {"closest": []})
        return {"tool": tool_id, "params": params}


class ProtocolTest(unittest.TestCase):
    def setUp(self):
        self.rec = Recorder()
        self.proto = BridgeProtocol(
            TOKEN,
            {
                "ping": self.rec.method("ping", {"version": "9"}),
                "call": self.rec.method("call"),
                "fail": self.rec.method("fail", exc=ToolError("invalid_params", "params.x: bad", {"path": "x"})),
                "crash": self.rec.method("crash", exc=ZeroDivisionError("division by zero")),
            },
        )

    def send(self, obj_or_raw):
        raw = obj_or_raw if isinstance(obj_or_raw, bytes) else json.dumps(obj_or_raw).encode("utf-8")
        out = self.proto.handle_line(raw)
        self.assertIsInstance(out, bytes)
        self.assertTrue(out.endswith(b"\n"))
        self.assertEqual(out.count(b"\n"), 1, "one response line")
        return json.loads(out.decode("utf-8"))

    def req(self, **kw):
        base = {"id": 7, "token": TOKEN, "method": "ping", "params": {}}
        base.update(kw)
        return base

    def assertError(self, resp, code, rid=7):
        self.assertEqual(resp["id"], rid)
        self.assertIs(resp["ok"], False)
        self.assertEqual(resp["error"]["code"], code)
        self.assertIsInstance(resp["error"]["message"], str)
        self.assertTrue(resp["error"]["message"])
        self.assertNotIn("result", resp)

    def test_dispatch_returns_result_with_same_id(self):
        self.assertEqual(self.send(self.req()), {"id": 7, "ok": True, "result": {"version": "9"}})
        self.assertEqual(self.rec.calls, [("ping", {})])

    def test_string_id_is_echoed(self):
        self.assertEqual(self.send(self.req(id="abc"))["id"], "abc")

    def test_params_are_passed_to_the_method(self):
        self.send(self.req(method="call", params={"tool": "x", "params": {"a": 1}}))
        self.assertEqual(self.rec.calls, [("call", {"tool": "x", "params": {"a": 1}})])

    def test_accepts_str_line_and_trailing_newline(self):
        out = self.proto.handle_line(json.dumps(self.req()) + "\r\n")
        self.assertTrue(json.loads(out)["ok"])

    def test_wrong_token_is_unauthorized_and_runs_nothing(self):
        for token in ("cd" * 32, TOKEN[:-1], "", 123, None):
            with self.subTest(token=token):
                self.assertError(self.send(self.req(method="call", token=token)), "unauthorized")
        self.assertEqual(self.rec.calls, [])

    def test_missing_token_is_unauthorized_and_runs_nothing(self):
        req = self.req(method="call")
        del req["token"]
        self.assertError(self.send(req), "unauthorized")
        self.assertEqual(self.rec.calls, [])

    def test_unauthorized_wins_over_unknown_method_and_bad_params(self):
        # Audited: a wrong token on purpose (added nosec B106)
        self.assertError(self.send(self.req(token="x", method="nope", params=[])), "unauthorized")  # nosec B106

    def test_bad_json_is_bad_request(self):
        for raw in (b"{not json", b"\xff\xfe", b"[1, 2]", b'"ping"', b"null"):
            with self.subTest(raw=raw):
                self.assertError(self.send(raw), "bad_request", rid=None)
        self.assertEqual(self.rec.calls, [])

    def test_deeply_nested_json_is_bad_request_and_protocol_keeps_serving(self):
        # The decoder raises RecursionError (not ValueError) here; it must not escape handle_line.
        self.assertError(self.send(b"[" * 200000 + b"\n"), "bad_request", rid=None)
        self.assertEqual(self.rec.calls, [])
        self.assertEqual(self.send(self.req())["result"], {"version": "9"})

    def test_missing_or_bad_id_is_bad_request(self):
        req = self.req()
        del req["id"]
        self.assertError(self.send(req), "bad_request", rid=None)
        for rid in (True, 1.5, None, [1], {"a": 1}):
            with self.subTest(id=rid):
                self.assertError(self.send(self.req(id=rid)), "bad_request", rid=None)
        self.assertEqual(self.rec.calls, [])

    def test_missing_or_bad_method_is_bad_request(self):
        req = self.req()
        del req["method"]
        self.assertError(self.send(req), "bad_request")
        self.assertError(self.send(self.req(method=5)), "bad_request")
        self.assertEqual(self.rec.calls, [])

    def test_missing_or_bad_params_is_bad_request(self):
        req = self.req()
        del req["params"]
        self.assertError(self.send(req), "bad_request")
        for params in ([], "x", None, 3):
            with self.subTest(params=params):
                self.assertError(self.send(self.req(params=params)), "bad_request")
        self.assertEqual(self.rec.calls, [])

    def test_unknown_method(self):
        resp = self.send(self.req(method="explode"))
        self.assertError(resp, "unknown_method")
        self.assertIn("ping", resp["error"]["message"])
        self.assertEqual(self.rec.calls, [])

    def test_tool_error_is_reported_with_its_code_and_details(self):
        resp = self.send(self.req(method="fail"))
        self.assertError(resp, "invalid_params")
        self.assertEqual(resp["error"], {"code": "invalid_params", "message": "params.x: bad", "details": {"path": "x"}})

    def test_unexpected_exception_is_execution_error(self):
        resp = self.send(self.req(method="crash"))
        self.assertError(resp, "execution_error")
        self.assertIn("ZeroDivisionError", resp["error"]["message"])


class _Unprintable(Exception):
    def __str__(self):
        raise RuntimeError("no str")


class NothingEscapesTest(unittest.TestCase):
    """S3: whatever a request triggers, handle_line answers one execution_error line and keeps serving."""

    def setUp(self):
        circular = {}
        circular["self"] = circular
        # Whether a given nesting depth overflows the encoder depends on the interpreter and its C stack
        # (it encodes fine on some CI runners), so "deep" forces the RecursionError the encoder raises.
        self.too_deep = object()
        results = {"set": {"value": {1, 2}}, "circular": circular, "deep": {"value": self.too_deep}}
        self.calls = []

        def method(name):
            def run(params):
                self.calls.append(name)
                if name == "unprintable":
                    raise _Unprintable()
                if name == "exit":
                    raise SystemExit(3)
                if name == "bad_details":
                    raise ToolError("invalid_params", "bad", {"value": object()})
                return results[name]

            return run

        names = ["set", "circular", "deep", "unprintable", "exit", "bad_details"]
        self.proto = BridgeProtocol(TOKEN, dict({n: method(n) for n in names}, ping=lambda p: {"version": "9"}))

    def send(self, method, rid=5):
        line = json.dumps({"id": rid, "token": TOKEN, "method": method, "params": {}})
        too_deep = self.too_deep

        def dumps(obj, *args, **kwargs):
            if isinstance(obj, dict) and obj.get("result") == {"value": too_deep}:
                raise RecursionError("maximum recursion depth exceeded while encoding a JSON object")
            return json.dumps(obj, *args, **kwargs)

        with mock.patch.object(bridge_core, "json", types.SimpleNamespace(dumps=dumps, loads=json.loads)):
            out = self.proto.handle_line(line)
        self.assertTrue(out.endswith(b"\n"))
        self.assertEqual(out.count(b"\n"), 1)
        return json.loads(out.decode("utf-8"))

    def test_unserializable_results_are_execution_errors(self):
        for method in ("set", "circular", "deep", "bad_details"):
            with self.subTest(method=method):
                resp = self.send(method)
                self.assertEqual((resp["id"], resp["ok"], resp["error"]["code"]), (5, False, "execution_error"))
                self.assertIn("cannot be encoded as JSON", resp["error"]["message"])
        self.assertEqual(self.send("ping")["result"], {"version": "9"})

    def test_exception_without_str_is_execution_error(self):
        resp = self.send("unprintable")
        self.assertEqual((resp["id"], resp["error"]["code"]), (5, "execution_error"))
        self.assertIn("_Unprintable", resp["error"]["message"])

    def test_system_exit_from_a_method_is_execution_error(self):
        resp = self.send("exit")
        self.assertEqual((resp["id"], resp["error"]["code"]), (5, "execution_error"))
        self.assertIn("SystemExit", resp["error"]["message"])
        self.assertEqual(self.calls, ["exit"])

    def test_lone_surrogate_id_is_echoed_without_token(self):
        # JSON allows "\ud800"; it cannot be encoded as UTF-8, which must not escape handle_line.
        out = self.proto.handle_line(b'{"id": "\\ud800", "token": "x", "method": "set", "params": {}}')
        resp = json.loads(out.decode("utf-8"))
        self.assertEqual((resp["id"], resp["error"]["code"]), ("\ud800", "unauthorized"))
        self.assertEqual(self.calls, [])

    def test_lone_surrogate_in_a_result_is_sent(self):
        proto = BridgeProtocol(TOKEN, {"label": lambda p: {"label": "a\udcff"}})
        out = proto.handle_line(json.dumps({"id": 1, "token": TOKEN, "method": "label", "params": {}}))
        self.assertEqual(json.loads(out.decode("utf-8")), {"id": 1, "ok": True, "result": {"label": "a\udcff"}})


class MethodsTest(unittest.TestCase):
    def setUp(self):
        self.reg = FakeRegistry()
        self.proto = BridgeProtocol(TOKEN, make_methods(self.reg, "1.2.3"))

    def send(self, method, params):
        out = self.proto.handle_line(json.dumps({"id": 1, "token": TOKEN, "method": method, "params": params}))
        return json.loads(out)

    def test_method_names(self):
        self.assertEqual(set(make_methods(self.reg, "1")), {"ping", "find", "call", "inspect", "screenshot"})

    def test_ping_returns_version(self):
        self.assertEqual(self.send("ping", {})["result"], {"version": "1.2.3"})
        self.assertEqual(self.reg.calls, [])

    def test_find_maps_to_registry_find(self):
        resp = self.send("find", {"query": "pad"})
        self.assertEqual(resp["result"]["tools"][0]["id"], "partdesign.pad")
        self.send("find", {"query": "fillet edge", "limit": 3})
        self.assertEqual(self.reg.calls, [("find", "pad", 10), ("find", "fillet edge", 3)])

    def test_find_bad_params(self):
        for params in ({}, {"query": 5}, {"query": "x", "limit": 0}, {"query": "x", "limit": True},
                       {"query": "x", "limit": "3"}):
            with self.subTest(params=params):
                resp = self.send("find", params)
                self.assertEqual(resp["error"]["code"], "bad_request")
        self.assertEqual(self.reg.calls, [])

    def test_call_maps_to_registry_call(self):
        resp = self.send("call", {"tool": "partdesign.body", "params": {"name": "B"}})
        self.assertEqual(resp, {"id": 1, "ok": True,
                                "result": {"tool": "partdesign.body", "params": {"name": "B"}}})
        self.assertEqual(self.reg.calls, [("call", "partdesign.body", {"name": "B"})])

    def test_call_registry_error_passes_through(self):
        resp = self.send("call", {"tool": "boom", "params": {}})
        self.assertEqual(resp["error"], {"code": "unknown_tool", "message": "unknown tool 'boom'",
                                         "details": {"closest": []}})

    def test_call_bad_params(self):
        for params in ({}, {"tool": "x"}, {"params": {}}, {"tool": 3, "params": {}}, {"tool": "x", "params": []}):
            with self.subTest(params=params):
                self.assertEqual(self.send("call", params)["error"]["code"], "bad_request")
        self.assertEqual(self.reg.calls, [])

    def test_inspect_is_document_inspect(self):
        resp = self.send("inspect", {})
        self.assertEqual(resp["result"], {"tool": "document.inspect", "params": {}})

    def test_screenshot_is_view_screenshot(self):
        self.send("screenshot", {"view": "iso", "width": 320})
        self.send("screenshot", {})
        self.assertEqual(self.reg.calls, [("call", "view.screenshot", {"view": "iso", "width": 320}),
                                          ("call", "view.screenshot", {})])


if __name__ == "__main__":
    unittest.main()
