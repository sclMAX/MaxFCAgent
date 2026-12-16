"""MCP Streamable HTTP server (freecad/maxfcagent/mcp_http.py) against a fake bridge: host python, no FreeCAD."""

import contextlib
import http.client
import io
import json
import os
import shutil
import socket
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):
    if path not in sys.path:
        sys.path.insert(0, path)

from fake_bridge import DEFAULT_RESULTS, FakeBridge  # noqa: E402
from freecad.maxfcagent import mcp_http  # noqa: E402

TOOL_NAMES = {"find_commands", "call_command", "inspect_document", "screenshot"}
INSPECT = {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "inspect_document", "arguments": {}}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-http-test-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.bridge = FakeBridge(os.path.join(self.tmp, "bridge.json")).start()
        self.addCleanup(self.bridge.stop)
        self.server = mcp_http.start(self.bridge.bridge_file)
        self.addCleanup(self.server.stop)

    def headers(self, **extra):
        headers = {"Authorization": "Bearer " + self.server.secret, "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        headers.update(extra)
        return {k: v for k, v in headers.items() if v is not None}

    def http(self, method, body=None, path="/mcp", host=None, **headers):
        """(status, response headers, body bytes) of one request; ``host`` replaces the Host header."""
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=30)
        self.addCleanup(conn.close)
        data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode("utf-8"))
        conn.putrequest(method, path, skip_host=host is not None)
        if host is not None:
            conn.putheader("Host", host)
        all_headers = self.headers(**headers)
        if data is not None:
            all_headers["Content-Length"] = str(len(data))
        for name, value in all_headers.items():
            conn.putheader(name, value)
        conn.endheaders(data)
        resp = conn.getresponse()
        return resp.status, resp.headers, resp.read()

    def rpc(self, msg, **headers):
        status, resp_headers, body = self.http("POST", msg, **headers)
        self.assertEqual(status, 200, body)
        self.assertEqual(resp_headers["Content-Type"], "application/json")
        return resp_headers, json.loads(body)


class ProtocolTests(Base):
    def test_initialize_tools_list_and_call_round_trip_through_the_bridge(self):
        headers, init = self.rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                  "params": {"protocolVersion": "2025-11-25", "capabilities": {},
                                             "clientInfo": {"name": "t", "version": "0"}}})
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(init["result"]["serverInfo"]["name"], "maxfcagent")
        self.assertTrue(headers["Mcp-Session-Id"])
        _, listed = self.rpc({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual({t["name"] for t in listed["result"]["tools"]}, TOOL_NAMES)
        _, called = self.rpc(INSPECT)
        self.assertEqual(called["id"], 3)
        self.assertFalse(called["result"]["isError"])
        self.assertEqual(json.loads(called["result"]["content"][0]["text"]), DEFAULT_RESULTS["inspect"])
        self.assertEqual([(r["method"], r["token"]) for r in self.bridge.requests], [("inspect", self.bridge.token)])

    def test_call_command_reaches_the_bridge_with_its_params(self):
        _, called = self.rpc({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
            "name": "call_command", "arguments": {"command": "partdesign.pad", "params": {"length": 5}}}})
        self.assertFalse(called["result"]["isError"])
        [req] = self.bridge.requests
        self.assertEqual((req["method"], req["params"]), ("call", {"tool": "partdesign.pad", "params": {"length": 5}}))

    def test_session_id_header_only_on_initialize(self):
        headers, _ = self.rpc({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        other, _ = self.rpc({"jsonrpc": "2.0", "id": 2, "method": "ping"})
        self.assertGreaterEqual(len(headers["Mcp-Session-Id"]), 16)
        self.assertIsNone(other["Mcp-Session-Id"])

    def test_server_discover_and_unknown_methods_get_http_200_with_minus_32601(self):
        # Claude and Antigravity probe server/discover first and fall back to initialize only on this answer.
        for method in ("server/discover", "resources/list"):
            _, reply = self.rpc({"jsonrpc": "2.0", "id": 9, "method": method, "params": {}})
            self.assertEqual(reply["error"]["code"], -32601, method)
            self.assertEqual(reply["id"], 9)

    def test_notifications_and_responses_get_202_with_an_empty_body(self):
        for msg in ({"jsonrpc": "2.0", "method": "notifications/initialized"},
                    {"jsonrpc": "2.0", "method": "notifications/roots/list_changed", "params": {}},
                    {"jsonrpc": "2.0", "id": 5, "result": {}}):
            status, headers, body = self.http("POST", msg)
            self.assertEqual((status, body), (202, b""), msg)
        self.assertEqual(self.bridge.requests, [])

    def test_invalid_json_is_400_parse_error(self):
        status, _, body = self.http("POST", b"{not json")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(body)["error"]["code"], -32700)

    def test_get_is_405_and_delete_is_200(self):
        status, headers, body = self.http("GET")
        self.assertEqual((status, body), (405, b""))
        self.assertEqual(headers["Allow"], "POST, DELETE")
        status, _, body = self.http("DELETE")
        self.assertEqual((status, body), (200, b""))

    def test_other_paths_are_404(self):
        status, _, _ = self.http("POST", INSPECT, path="/other")
        self.assertEqual(status, 404)
        self.assertEqual(self.bridge.requests, [])


class SecurityTests(Base):
    def assert_refused(self, status, expected):
        self.assertEqual(status, expected)
        self.assertEqual(self.bridge.requests, [], "nothing reached the bridge")

    def test_missing_or_wrong_bearer_is_401_and_runs_nothing(self):
        for auth in (None, "Bearer wrong", self.server.secret, "Bearer " + self.server.secret + "x",
                     "bearer " + self.server.secret, "Basic " + self.server.secret):
            for method in ("POST", "GET", "DELETE"):
                status, headers, _ = self.http(method, INSPECT if method == "POST" else None, Authorization=auth)
                self.assert_refused(status, 401)
                self.assertEqual(headers["WWW-Authenticate"], "Bearer")

    def test_any_origin_is_403(self):
        for origin in ("http://evil.example", "http://127.0.0.1:%d" % self.server.port, "null"):
            status, _, _ = self.http("POST", INSPECT, Origin=origin)
            self.assert_refused(status, 403)

    def test_host_other_than_loopback_with_our_port_is_403(self):
        port = self.server.port
        for host in ("evil.example:%d" % port, "127.0.0.1:%d" % (port + 1), "127.0.0.1", "localhost",
                     "0.0.0.0:%d" % port, ""):
            status, _, _ = self.http("POST", INSPECT, host=host)
            self.assert_refused(status, 403)
        for host in ("127.0.0.1:%d" % port, "localhost:%d" % port, "LOCALHOST:%d" % port):
            _, _, body = self.http("POST", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, host=host)
            self.assertEqual(json.loads(body)["result"], {}, host)

    def test_body_over_the_cap_is_413_without_reading_it(self):
        with socket.create_connection(("127.0.0.1", self.server.port), timeout=30) as sock:
            sock.sendall(("POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nAuthorization: Bearer %s\r\n"
                          "Content-Type: application/json\r\nContent-Length: %d\r\n\r\n"
                          % (self.server.port, self.server.secret, mcp_http.MAX_BODY + 1)).encode("ascii"))
            reply = sock.makefile("rb").readline()
        self.assertEqual(reply.split()[1], b"413")
        self.assertEqual(self.bridge.requests, [])

    def test_body_at_the_cap_is_accepted(self):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("ascii")
        body += b" " * (mcp_http.MAX_BODY - len(body))
        status, _, reply = self.http("POST", body)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(reply)["result"], {})

    def test_post_without_content_length_is_411(self):
        with socket.create_connection(("127.0.0.1", self.server.port), timeout=30) as sock:
            sock.sendall(("POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nAuthorization: Bearer %s\r\n\r\n"
                          % (self.server.port, self.server.secret)).encode("ascii"))
            reply = sock.makefile("rb").readline()
        self.assertEqual(reply.split()[1], b"411")

    def test_secret_is_per_server_and_urlsafe_32_bytes(self):
        other = mcp_http.start(self.bridge.bridge_file)
        self.addCleanup(other.stop)
        self.assertNotEqual(other.secret, self.server.secret)
        self.assertEqual(len(self.server.secret), 43)  # secrets.token_urlsafe(32)

    def test_listens_on_loopback_only_at_mcp(self):
        self.assertEqual(self.server.url, "http://127.0.0.1:%d/mcp" % self.server.port)
        self.assertEqual(self.server.address[0], "127.0.0.1")

    def test_nothing_is_logged_and_the_secret_never_is(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.http("POST", INSPECT)
            self.http("POST", INSPECT, Authorization="Bearer wrong")
            self.http("POST", INSPECT, Origin="http://evil.example")
            self.http("GET")
            self.http("POST", b"{bad")
        self.assertEqual((out.getvalue(), err.getvalue()), ("", ""))


class LifecycleTests(Base):
    def test_stop_releases_the_port(self):
        port = self.server.port
        self.assertEqual(self.http("DELETE")[0], 200)
        self.server.stop()
        with self.assertRaises(ConnectionRefusedError):
            socket.create_connection(("127.0.0.1", port), timeout=5).close()
        self.server.stop()  # a second stop is a no-op

    def test_stop_ends_open_keep_alive_connections_too(self):
        # Verify D1: a connection opened before stop() must not reach the bridge after it.
        conn = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        self.addCleanup(conn.close)
        conn.request("POST", "/mcp", json.dumps(INSPECT), self.headers())
        conn.getresponse().read()
        calls = len(self.bridge.requests)
        self.server.stop()
        try:
            conn.request("POST", "/mcp", json.dumps(INSPECT), self.headers())
            status = conn.getresponse().status
        except (OSError, http.client.HTTPException):
            status = None
        self.assertNotEqual(status, 200)
        self.assertEqual(len(self.bridge.requests), calls, "no tool call after stop()")

    def test_an_idle_connection_is_closed_after_the_idle_timeout(self):
        # Verify D2: an idle (unauthenticated) connection does not hold a server thread forever.
        with mock.patch.object(mcp_http._Handler, "timeout", 0.3):
            sock = socket.create_connection(("127.0.0.1", self.server.port), timeout=5)
            self.addCleanup(sock.close)
            self.assertEqual(sock.recv(1), b"", "the server closes the idle connection")

    def test_the_idle_timeout_outlasts_the_agents_keep_alive(self):
        # Node's undici closes idle sockets after 4 s; Go and hyper clients after 90 s.
        self.assertGreaterEqual(mcp_http._Handler.timeout, 120)

    def test_a_client_that_disconnects_early_writes_nothing_to_stderr(self):
        # Verify D3: FreeCAD shows stderr in the Report view; unauthenticated clients must not fill it.
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            sock = socket.create_connection(("127.0.0.1", self.server.port), timeout=5)
            sock.sendall(b"POST /mcp HTTP/1.1\r\n")
            sock.close()
            time.sleep(0.5)
        self.assertEqual(err.getvalue(), "")

    def test_a_body_sent_after_stop_does_not_reach_the_bridge(self):
        # Review R1-001: a request admitted before stop() whose body arrives after it.
        body = json.dumps(INSPECT).encode("utf-8")
        sock = socket.create_connection(("127.0.0.1", self.server.port), timeout=10)
        self.addCleanup(sock.close)
        head = ("POST /mcp HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nAuthorization: Bearer %s\r\n"
                "Content-Type: application/json\r\nContent-Length: %d\r\n\r\n"
                % (self.server.port, self.server.secret, len(body)))
        sock.sendall(head.encode("ascii"))
        time.sleep(0.3)  # the handler is admitted and waits for the body
        self.server.stop()
        sock.sendall(body)
        status_line = sock.makefile("rb").readline()
        self.assertNotIn(b" 200 ", status_line)
        self.assertEqual(self.bridge.requests, [], "no tool call after stop()")

    def test_an_internal_error_is_a_json_rpc_error_not_a_dropped_connection(self):
        # Review R3-001/R4-001: a failure while answering reaches the agent as JSON-RPC -32603.
        err = io.StringIO()
        with mock.patch.object(self.server.mcp, "_respond", side_effect=RuntimeError("boom")), \
                contextlib.redirect_stderr(err):
            _, called = self.rpc(INSPECT)
        self.assertEqual(called["id"], 3)
        self.assertEqual(called["error"]["code"], -32603)
        self.assertIn("RuntimeError: boom", err.getvalue(), "the failure is diagnosable in FreeCAD's report view")
        self.assertNotIn(self.server.secret, err.getvalue())

    def test_unreachable_bridge_is_a_tool_error_not_a_crash(self):
        self.bridge.stop()
        os.unlink(self.bridge.bridge_file)
        _, called = self.rpc(INSPECT)
        self.assertTrue(called["result"]["isError"])
        self.assertIn("not reachable", called["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
