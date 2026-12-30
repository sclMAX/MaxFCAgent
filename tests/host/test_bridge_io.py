"""S8 bridge I/O: bridge file (lookup, permissions, atomic write, removal) and the loopback JSON-lines
server, driven from host python with fake methods (no FreeCAD)."""

# Audited: invented tokens for bridge files in a temporary folder (added nosec B105)
import io
import json
import os
import select
import shutil
import socket
import stat
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, HERE):  # HERE: host_os, however the suite is invoked
    if path not in sys.path:
        sys.path.insert(0, path)

from host_os import WINDOWS, without_getuid  # noqa: E402
from freecad.maxfcagent import bridge  # noqa: E402

BIG = 8 * 1024 * 1024  # bytes of payload in the "big" response


class BridgeFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def assertMode(self, path, mode):
        if not WINDOWS:  # which has no such modes: there the folder is private (%LOCALAPPDATA%)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), mode)

    @unittest.skipIf(WINDOWS, "Windows has its own place for the file: the test of %LOCALAPPDATA% checks it")
    def test_lookup_order(self):
        env = {"MAXFCAGENT_BRIDGE_FILE": "/x/b.json", "XDG_RUNTIME_DIR": "/run/user/7"}
        self.assertEqual(bridge.bridge_file_path(env), "/x/b.json")
        self.assertEqual(bridge.bridge_file_path({"XDG_RUNTIME_DIR": "/run/user/7"}),
                         "/run/user/7/maxfcagent/bridge.json")
        self.assertEqual(bridge.bridge_file_path({"MAXFCAGENT_BRIDGE_FILE": "", "XDG_RUNTIME_DIR": ""}),
                         os.path.join(tempfile.gettempdir(), "maxfcagent-%d" % os.getuid(), "bridge.json"))

    def test_write_creates_private_dir_and_file_atomically(self):
        path = os.path.join(self.tmp, "maxfcagent", "bridge.json")
        info = {"port": 1234, "token": "t", "pid": 1, "version": "v"}  # nosec B105
        bridge.write_bridge_file(path, info)
        self.assertMode(os.path.dirname(path), 0o700)
        self.assertMode(path, 0o600)
        with open(path) as fh:
            self.assertEqual(json.load(fh), info)
        self.assertEqual(os.listdir(os.path.dirname(path)), ["bridge.json"], "no temp file left behind")
        bridge.write_bridge_file(path, dict(info, port=99))  # replaces
        with open(path) as fh:
            self.assertEqual(json.load(fh)["port"], 99)
        self.assertMode(path, 0o600)

    def test_windows_keeps_the_file_in_the_users_own_app_data(self):
        """Windows has no os.getuid; %LOCALAPPDATA% is the user's own, so no owner has to be checked there."""
        local = os.path.join(self.tmp, "Local")
        path = os.path.join(local, "maxfcagent", "bridge.json")
        info = {"port": 1, "token": "t", "pid": 1, "version": "v"}  # nosec B105
        with without_getuid():
            self.assertEqual(bridge.bridge_file_path({"LOCALAPPDATA": local}), path)
            self.assertEqual(bridge.bridge_file_path({"LOCALAPPDATA": local, "XDG_RUNTIME_DIR": self.tmp}), path,
                             "a folder others may read, and there is no owner to check")
            self.assertEqual(bridge.bridge_file_path({"LOCALAPPDATA": local, "MAXFCAGENT_BRIDGE_FILE": "b"}), "b")
            self.assertEqual(bridge.bridge_file_path({}),
                             os.path.join(os.path.expanduser("~"), "AppData", "Local", "maxfcagent", "bridge.json"))
            for port in (1, 2):  # the second write finds the folder there
                bridge.write_bridge_file(path, dict(info, port=port))
                with open(path) as fh:
                    self.assertEqual(json.load(fh)["port"], port)
            with self.assertRaisesRegex(RuntimeError, "is not a directory owned by this user"):
                bridge.write_bridge_file(os.path.join(path, "bridge.json"), info)

    def test_remove_only_removes_own_file(self):
        path = os.path.join(self.tmp, "bridge.json")
        bridge.write_bridge_file(path, {"port": 1, "token": "other", "pid": 1, "version": "v"})  # nosec B105
        bridge.remove_bridge_file(path, "mine")
        self.assertTrue(os.path.exists(path), "a newer bridge's file must survive")
        bridge.remove_bridge_file(path, "other")
        self.assertFalse(os.path.exists(path))
        bridge.remove_bridge_file(path, "other")  # missing file: no error


class LogTest(unittest.TestCase):
    def test_log_goes_to_the_freecad_console_inside_freecad_and_to_stderr_elsewhere(self):
        console = mock.Mock()
        with mock.patch.dict(sys.modules, {"FreeCAD": mock.Mock(Console=console)}), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            bridge.log("inside")
        console.PrintWarning.assert_called_once_with("inside\n")
        self.assertEqual(err.getvalue(), "")
        with mock.patch.dict(sys.modules), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            sys.modules.pop("FreeCAD", None)
            bridge.log("outside")
        self.assertEqual(err.getvalue(), "outside\n")


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="maxfcagent-test-")
        self.bridge_file = os.path.join(self.tmp, "run", "bridge.json")
        self.calls = []

        def ping(params):
            self.calls.append(("ping", params))
            return {"version": "test"}

        def call(params):
            self.calls.append(("call", params))
            return {"echo": params}

        def big(params):
            self.calls.append(("big", params))
            return {"data": "x" * BIG}

        def unserializable(params):
            self.calls.append(("unserializable", params))
            return {"value": {1, 2}}

        def slow(params):
            self.calls.append(("slow", params))
            time.sleep(params["seconds"])
            return {}

        methods = {"ping": ping, "call": call, "big": big, "unserializable": unserializable, "slow": slow}
        self.bridge = bridge.Bridge(methods=methods, bridge_file=self.bridge_file, version="test").start()
        self.poll_times = []

    def tearDown(self):
        self.bridge.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_client_logged(self, client, timeout=10):
        """``run_client``, and the lines the bridge logged meanwhile (stderr, as outside FreeCAD)."""
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            result = self.run_client(client, timeout)
        return result, err.getvalue().splitlines()

    def run_client(self, client, timeout=10):
        """Run ``client`` in a thread while this (main) thread serves, like FreeCAD does."""
        box = {}

        def target():
            try:
                box["result"] = client()
            except BaseException as exc:  # reported in the main thread
                box["error"] = exc

        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        deadline = time.monotonic() + timeout
        while thread.is_alive() and time.monotonic() < deadline:
            started = time.monotonic()
            self.bridge.poll(0.02)
            self.poll_times.append(time.monotonic() - started)
        thread.join(0.1)
        self.assertFalse(thread.is_alive(), "client did not finish")
        if "error" in box:
            raise box["error"]
        return box["result"]

    def connect(self, rcvbuf=None):
        if rcvbuf is None:
            sock = socket.create_connection(("127.0.0.1", self.bridge.port), timeout=5)
        else:  # a small receive window, so the bridge cannot hand a big response to the kernel at once
            sock = socket.socket()
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, rcvbuf)
            sock.settimeout(5)
            sock.connect(("127.0.0.1", self.bridge.port))
        return sock, sock.makefile("rb")

    def line(self, method, params=None, token=None, rid=1):
        return json.dumps({"id": rid, "token": token or self.bridge.token, "method": method,
                           "params": params or {}}).encode() + b"\n"

    def exchange(self, requests, token=None):
        def client():
            sock, reader = self.connect()
            with sock, reader:
                out = []
                for req in requests:
                    req = dict(req)
                    req.setdefault("token", token or self.bridge.token)
                    sock.sendall(json.dumps(req).encode() + b"\n")
                    out.append(json.loads(reader.readline()))
                return out

        return self.run_client(client)

    def test_bridge_file_describes_the_listener(self):
        with open(self.bridge_file) as fh:
            info = json.load(fh)
        self.assertEqual(set(info), {"port", "token", "pid", "version"})
        self.assertEqual(info["port"], self.bridge.port)
        self.assertEqual(info["pid"], os.getpid())
        self.assertEqual(info["version"], "test")
        self.assertRegex(info["token"], r"^[0-9a-f]{64}$")
        if not WINDOWS:  # which has no such modes
            self.assertEqual(stat.S_IMODE(os.stat(self.bridge_file).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.bridge_file)).st_mode), 0o700)

    def test_listens_on_loopback_only(self):
        self.assertEqual(self.bridge.address[0], "127.0.0.1")

    def test_token_is_fresh_per_start(self):
        other = bridge.Bridge(methods={}, bridge_file=os.path.join(self.tmp, "b2.json")).start()
        try:
            self.assertNotEqual(other.token, self.bridge.token)
        finally:
            other.stop()

    def test_ping_and_several_requests_on_one_connection(self):
        out = self.exchange([
            {"id": 1, "method": "ping", "params": {}},
            {"id": "two", "method": "call", "params": {"tool": "x"}},
        ])
        self.assertEqual(out, [{"id": 1, "ok": True, "result": {"version": "test"}},
                               {"id": "two", "ok": True, "result": {"echo": {"tool": "x"}}}])

    def test_one_request_per_connection(self):
        for i in range(3):
            self.assertTrue(self.exchange([{"id": i, "method": "ping", "params": {}}])[0]["ok"])
        self.assertEqual(len(self.calls), 3)

    def ask(self, during, after=lambda sock, reader: None):
        """What ``client_gone()`` said before and after ``during(sock)`` ran inside a request of a client, and what
        ``after(sock, reader)`` gave once the request ended (S6, odd/tasks/release-0.1.md)."""
        box, seen, running, go_on = {}, [], threading.Event(), threading.Event()

        def asking(params):
            seen.append(self.bridge.client_gone())
            running.set()
            go_on.wait(5)
            deadline = time.monotonic() + 0.5  # what the client did takes a moment to arrive
            while not self.bridge.client_gone() and time.monotonic() < deadline:
                time.sleep(0.01)
            seen.append(self.bridge.client_gone())
            return {}

        self.bridge.methods["ask"] = asking

        def client():
            sock, reader = self.connect()
            with sock, reader:
                sock.sendall(self.line("ask"))
                running.wait(5)
                during(sock)
                go_on.set()
                box["after"] = after(sock, reader)

        self.run_client(client)
        return seen, box["after"]

    def test_client_gone_is_false_while_the_client_waits_and_without_a_request(self):
        self.assertFalse(self.bridge.client_gone())
        seen, answer = self.ask(lambda sock: None, lambda sock, reader: json.loads(reader.readline()))
        self.assertEqual((seen, answer), ([False, False], {"id": 1, "ok": True, "result": {}}))
        self.assertFalse(self.bridge.client_gone())

    def test_client_gone_once_it_closes_or_resets_the_connection(self):
        def close(sock):
            sock.shutdown(socket.SHUT_RDWR)

        def reset(sock):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
            socket.close(sock.detach())  # os.close() is not for the sockets of Windows

        for leave in (close, reset):
            with self.subTest(leave.__name__):
                self.assertEqual(self.ask(leave)[0], [False, True])
                self.assertTrue(self.exchange([{"id": 1, "method": "ping", "params": {}}])[0]["ok"], "still serving")

    def test_client_gone_with_a_half_closed_client_which_still_gets_its_answer(self):
        seen, answer = self.ask(lambda sock: sock.shutdown(socket.SHUT_WR),
                                lambda sock, reader: json.loads(reader.readline()))
        self.assertEqual((seen, answer), ([False, True], {"id": 1, "ok": True, "result": {}}))

    def test_client_gone_leaves_the_requests_already_sent(self):
        seen, answers = self.ask(lambda sock: sock.sendall(self.line("ping", rid=2) + self.line("ping", rid=3)),
                                 lambda sock, reader: [json.loads(reader.readline())["id"] for _ in range(3)])
        self.assertEqual((seen, answers), ([False, False], [1, 2, 3]))

    def test_wrong_token_runs_nothing(self):
        out = self.exchange([{"id": 1, "method": "call", "params": {}}], token="0" * 64)
        self.assertEqual(out[0]["error"]["code"], "unauthorized")
        self.assertEqual(self.calls, [])

    def test_bad_json_and_unknown_method(self):
        def client():
            sock, reader = self.connect()
            with sock, reader:
                sock.sendall(b"{oops\n")
                first = json.loads(reader.readline())
                sock.sendall(json.dumps({"id": 2, "token": self.bridge.token, "method": "nope",
                                         "params": {}}).encode() + b"\n")
                return first, json.loads(reader.readline())

        bad, unknown = self.run_client(client)
        self.assertEqual((bad["id"], bad["error"]["code"]), (None, "bad_request"))
        self.assertEqual((unknown["id"], unknown["error"]["code"]), (2, "unknown_method"))

    def test_requests_run_in_arrival_order_across_connections(self):
        def client():
            a, ra = self.connect()
            b, rb = self.connect()
            with a, ra, b, rb:
                a.sendall(json.dumps({"id": 1, "token": self.bridge.token, "method": "call",
                                      "params": {"n": 1}}).encode() + b"\n")
                ra.readline()
                b.sendall(json.dumps({"id": 2, "token": self.bridge.token, "method": "call",
                                      "params": {"n": 2}}).encode() + b"\n")
                rb.readline()

        self.run_client(client)
        self.assertEqual(self.calls, [("call", {"n": 1}), ("call", {"n": 2})])

    def test_oversized_line_is_bad_request_and_closes(self):
        def client():
            sock, reader = self.connect()
            with sock, reader:
                sock.sendall(b"x" * 300)
                resp = json.loads(reader.readline())
                return resp, reader.readline()

        with mock.patch.object(bridge, "MAX_LINE", 256):
            resp, rest = self.run_client(client)
        self.assertEqual(resp["error"]["code"], "bad_request")
        self.assertEqual(rest, b"", "connection closed after an oversized line")
        self.assertEqual(self.calls, [])

    # ------------------------------------------------------------------ S3 hardening

    def test_slow_reader_never_blocks_the_serving_thread_and_gets_the_whole_response(self):
        def client():
            sock, reader = self.connect(rcvbuf=4096)
            with sock, reader:
                sock.sendall(self.line("big"))
                time.sleep(2)  # not reading: the response cannot all be written now
                sock.settimeout(30)
                return json.loads(reader.readline())

        resp = self.run_client(client, timeout=60)
        self.assertEqual(resp, {"id": 1, "ok": True, "result": {"data": "x" * BIG}})
        self.assertLess(max(self.poll_times), 1.0, "a poll() blocked on a client that was not reading")

    def test_client_that_stops_reading_is_dropped_after_the_stall_timeout(self):
        def client():
            sock, reader = self.connect(rcvbuf=4096)
            with sock, reader:
                port = sock.getsockname()[1]
                sock.sendall(self.line("big"))
                time.sleep(1.5)  # no write progress for longer than the stall timeout: dropped meanwhile
                sock.settimeout(10)
                received = reader.read()  # what was already in flight, then EOF
            sock, reader = self.connect()
            with sock, reader:  # the bridge keeps serving others
                sock.sendall(self.line("ping", rid=2))
                return received, json.loads(reader.readline()), port

        with mock.patch.object(bridge, "OUTPUT_STALL_TIMEOUT", 0.5, create=True):
            (received, ping, port), logged = self.run_client_logged(client, timeout=60)
        self.assertLess(len(received), BIG, "the response was cut off when the connection was dropped")
        self.assertFalse(received.endswith(b"\n"))
        self.assertEqual(ping, {"id": 2, "ok": True, "result": {"version": "test"}})
        self.assertEqual(logged, ["MaxFCAgent bridge: closing the connection from 127.0.0.1:%d: "
                                  "no response byte could be written for 0.5 s" % port])
        self.assertLess(max(self.poll_times), 1.0, "a poll() blocked on a client that was not reading")

    def test_a_stalled_client_is_dropped_also_when_the_system_takes_a_send_of_any_size(self):
        """Windows: a socket with nothing waiting takes the whole of a send, however large, and then no more."""
        real_send, taken = socket.socket.send, {}

        def send(sock, data):
            sent = real_send(sock, data)
            return sent if sock in taken else taken.setdefault(sock, len(data))

        def client():
            sock, reader = self.connect(rcvbuf=4096)
            with sock, reader:
                sock.sendall(self.line("big"))
                time.sleep(1.0)  # not reading, for longer than the stall timeout
                return reader.read()  # until the bridge closes the connection

        with mock.patch.object(bridge, "OUTPUT_STALL_TIMEOUT", 0.3), mock.patch.object(socket.socket, "send", send):
            received, logged = self.run_client_logged(client)
        self.assertLess(len(received), BIG)
        self.assertEqual(len(logged), 1)
        self.assertIn("no response byte could be written for 0.3 s", logged[0])

    def test_concurrent_connections_are_capped(self):
        def client():
            a, ra = self.connect()
            b, rb = self.connect()
            with a, ra, b, rb:
                c, rc = self.connect()
                with c, rc:
                    refused = json.loads(rc.readline())
                    rest = rc.read()
                for i, (sock, reader) in enumerate(((a, ra), (b, rb))):
                    sock.sendall(self.line("ping", rid=i))
                    self.assertTrue(json.loads(reader.readline())["ok"])
            d, rd = self.connect()  # a and b are closed: room again
            with d, rd:
                d.sendall(self.line("ping", rid=3))
                return refused, rest, json.loads(rd.readline())

        with mock.patch.object(bridge, "MAX_CONNECTIONS", 2, create=True):
            refused, rest, later = self.run_client(client)
        self.assertEqual((refused["id"], refused["ok"], refused["error"]["code"]), (None, False, "bad_request"))
        self.assertIn("too many connections", refused["error"]["message"])
        self.assertEqual(rest, b"", "the refused connection is closed")
        self.assertEqual(later, {"id": 3, "ok": True, "result": {"version": "test"}})
        self.assertEqual([c[0] for c in self.calls], ["ping", "ping", "ping"])

    def test_unauthenticated_lines_have_a_small_cap(self):
        padding = {"pad": "y" * 2000}

        def rejected(data):
            sock, reader = self.connect()
            with sock, reader:
                sock.sendall(data)
                return json.loads(reader.readline()), reader.read()

        def client():
            no_token = rejected(b"x" * 2000)  # no newline yet: rejected while still arriving
            wrong = rejected(self.line("call", padding, token="0" * 64))
            sock, reader = self.connect()
            with sock, reader:
                sock.sendall(self.line("call", padding))
                valid = json.loads(reader.readline())
            return no_token, wrong, valid

        with mock.patch.object(bridge, "MAX_UNAUTH_LINE", 1024, create=True):
            no_token, wrong, valid = self.run_client(client)
        for resp, rest in (no_token, wrong):
            self.assertEqual((resp["id"], resp["error"]["code"]), (None, "bad_request"))
            self.assertEqual(resp["error"]["message"],
                             "request line longer than 1024 bytes without a valid token near its start")
            self.assertEqual(rest, b"", "connection closed")
        self.assertEqual(valid, {"id": 1, "ok": True, "result": {"echo": padding}})
        self.assertEqual(self.calls, [("call", padding)], "only the authenticated line ran")

    # ------------------------------------------------------------------ S14 follow-ups

    def test_connections_without_an_authenticated_line_are_closed_after_the_deadline(self):
        def client():
            idle, ri = self.connect()
            wrong, rw = self.connect()
            with idle, ri, wrong, rw:
                ports.extend((idle.getsockname()[1], wrong.getsockname()[1]))
                idle.sendall(b'{"id": 1')  # an unfinished line
                wrong.sendall(self.line("ping", token="0" * 64))  # a complete line, but not authenticated
                unauthorized = json.loads(rw.readline())
                started = time.monotonic()
                closed = ri.read(), rw.read(), time.monotonic() - started
                # Both slots were held by those two; the client still has them open, the bridge freed them.
                sock, reader = self.connect()
                with sock, reader:
                    sock.sendall(self.line("ping", rid=2))
                    first = json.loads(reader.readline())
                    time.sleep(1.0)  # authenticated now: the deadline no longer applies
                    sock.sendall(self.line("ping", rid=3))
                    return unauthorized, closed, first, json.loads(reader.readline())

        ports = []
        with mock.patch.multiple(bridge, MAX_CONNECTIONS=2, AUTH_DEADLINE=0.5, create=True):
            (unauthorized, closed, first, second), logged = self.run_client_logged(client)
        self.assertEqual(unauthorized["error"]["code"], "unauthorized")
        idle_rest, wrong_rest, elapsed = closed
        reason = "no line with a valid token within 0.5 s of connecting"
        expected = {"id": None, "ok": False,
                    "error": {"code": "unauthorized", "message": reason + "; closing the connection"}}
        for rest in (idle_rest, wrong_rest):  # both still read: each gets one error line, then EOF
            self.assertTrue(rest.endswith(b"\n"))
            self.assertEqual([json.loads(line) for line in rest.splitlines()], [expected])
        self.assertLess(elapsed, 3.0)
        self.assertEqual(sorted(logged), sorted("MaxFCAgent bridge: closing the connection from 127.0.0.1:%d: %s"
                                                % (port, reason) for port in ports))
        self.assertEqual(first, {"id": 2, "ok": True, "result": {"version": "test"}})
        self.assertEqual(second, {"id": 3, "ok": True, "result": {"version": "test"}})
        self.assertEqual(self.calls, [("ping", {}), ("ping", {})])

    def test_a_slow_request_does_not_expire_a_waiting_connection(self):
        # A request that holds the serving thread past the deadline must not cost others their slot.
        def client():
            waiting, rw = self.connect()
            busy, rb = self.connect()
            with waiting, rw, busy, rb:
                time.sleep(0.1)  # both accepted
                busy.sendall(self.line("slow", {"seconds": 1.0}))
                time.sleep(0.2)  # the slow request is running
                waiting.sendall(self.line("ping", rid=2))
                return json.loads(rb.readline()), json.loads(rw.readline())

        with mock.patch.object(bridge, "AUTH_DEADLINE", 0.3, create=True):
            slow, ping = self.run_client(client)
        self.assertEqual(slow, {"id": 1, "ok": True, "result": {}})
        self.assertEqual(ping, {"id": 2, "ok": True, "result": {"version": "test"}})

    def test_a_slow_request_does_not_expire_a_long_first_line_waiting_behind_it(self):
        # The waiting line is longer than one read, so it is still incomplete when first served.
        padding = {"pad": "y" * (256 * 1024)}

        def client():
            waiting, rw = self.connect()
            busy, rb = self.connect()
            with waiting, rw, busy, rb:
                time.sleep(0.1)  # both accepted
                busy.sendall(self.line("slow", {"seconds": 1.0}))
                time.sleep(0.2)  # the slow request is running
                waiting.sendall(self.line("call", padding, rid=2))
                return json.loads(rb.readline()), json.loads(rw.readline())

        with mock.patch.object(bridge, "AUTH_DEADLINE", 0.3, create=True):
            slow, call = self.run_client(client)
        self.assertEqual(slow, {"id": 1, "ok": True, "result": {}})
        self.assertEqual(call, {"id": 2, "ok": True, "result": {"echo": padding}})

    # ------------------------------------------------------------------ S15 follow-ups

    def assert_slot_freed(self):
        """With MAX_CONNECTIONS=1, a new connection is served: the bridge freed the only slot."""
        sock, reader = self.connect()
        with sock, reader:
            sock.sendall(self.line("ping", rid=9))
            return json.loads(reader.readline())

    def test_a_peer_streaming_blank_lines_is_closed_after_the_auth_deadline(self):
        def client():
            sock, reader = self.connect()
            with sock, reader:
                started = time.monotonic()
                try:
                    while time.monotonic() - started < 3.0:
                        sock.sendall(b"\n")
                        if select.select([sock], [], [], 0.002)[0]:  # the error line or EOF: closed
                            break
                except OSError:  # reset: closed with blank lines still unread
                    pass
                elapsed = time.monotonic() - started
            return elapsed, self.assert_slot_freed()

        with mock.patch.multiple(bridge, MAX_CONNECTIONS=1, AUTH_DEADLINE=0.3, create=True):
            elapsed, ping = self.run_client(client)
        self.assertLess(elapsed, 2.0, "blank lines kept an unauthenticated connection open")
        self.assertEqual(ping, {"id": 9, "ok": True, "result": {"version": "test"}})
        self.assertEqual(self.calls, [("ping", {})])

    def test_a_peer_resending_lines_without_the_token_is_closed_after_the_auth_deadline(self):
        def client():
            sock, reader = self.connect()
            with sock, reader:
                started = time.monotonic()
                answers = []
                try:
                    while time.monotonic() - started < 3.0:
                        sock.sendall(self.line("call", token="0" * 64))
                        answer = reader.readline()
                        if not answer:
                            break
                        answers.append(json.loads(answer))
                        if answers[-1]["id"] is None:  # the deadline line
                            break
                except OSError:  # reset: closed with a line still unread
                    pass
                elapsed = time.monotonic() - started
            return elapsed, answers, self.assert_slot_freed()

        with mock.patch.multiple(bridge, MAX_CONNECTIONS=1, AUTH_DEADLINE=0.3, create=True):
            (elapsed, answers, ping), logged = self.run_client_logged(client)
        self.assertLess(elapsed, 2.0, "lines without the token kept an unauthenticated connection open")
        self.assertEqual({a["error"]["code"] for a in answers}, {"unauthorized"})
        self.assertEqual(ping, {"id": 9, "ok": True, "result": {"version": "test"}})
        self.assertEqual(self.calls, [("ping", {})], "no line without the token ran")
        self.assertEqual(len(logged), 1)
        self.assertRegex(logged[0], r"^MaxFCAgent bridge: closing the connection from 127\.0\.0\.1:\d+: "
                                    r"no line with a valid token within 0\.3 s of connecting$")

    def test_a_refused_peer_that_keeps_sending_is_closed_after_the_linger(self):
        def client():
            a, ra = self.connect()
            with a, ra:
                a.sendall(self.line("ping"))
                ra.readline()
                c, rc = self.connect()
                with c, rc:
                    refused = json.loads(rc.readline())
                    started = time.monotonic()
                    try:
                        while time.monotonic() - started < 3.0:
                            c.sendall(b"x" * 100)
                            time.sleep(0.002)
                    except OSError:  # the bridge closed it: the data sent after that was reset
                        pass
                    return refused, time.monotonic() - started

        with mock.patch.multiple(bridge, MAX_CONNECTIONS=1, REFUSAL_LINGER=0.3, create=True):
            refused, elapsed = self.run_client(client)
        self.assertEqual(refused["error"]["code"], "bad_request")
        self.assertLess(elapsed, 2.0, "sending kept a refused connection open past the linger")
        self.assertEqual(self.calls, [("ping", {})])

    def test_reading_stops_while_output_is_unread(self):
        def client():
            sock, reader = self.connect(rcvbuf=4096)
            with sock, reader:
                # Lines already buffered behind the big request, and lines sent while its output waits.
                sock.sendall(self.line("big") + b"".join(self.line("ping", rid=i) for i in range(2, 7)))
                time.sleep(0.3)
                sock.sendall(b"".join(self.line("ping", rid=i) for i in range(7, 12)))
                time.sleep(0.7)
                held = list(self.calls)
                sock.settimeout(30)
                return held, [json.loads(reader.readline()) for _ in range(11)]

        with mock.patch.object(bridge, "READ_PAUSE_OUTPUT", 64 * 1024, create=True):
            held, responses = self.run_client(client, timeout=60)
        self.assertEqual(held, [("big", {})], "no request ran while the big response was unread")
        self.assertEqual([r["id"] for r in responses], list(range(1, 12)))
        self.assertEqual(responses[0]["result"], {"data": "x" * BIG})
        self.assertEqual(self.calls, [("big", {})] + [("ping", {})] * 10)

    def test_unauthenticated_connection_has_a_small_pending_output_cap(self):
        count = 150000  # "{}" lines; each answer is ~100 bytes, far more than the kernel buffers hold

        def flood(first=b""):
            sock, reader = self.connect(rcvbuf=4096)
            with sock, reader:
                sock.sendall(first + b"{}\n" * count)
                time.sleep(1.0)  # not reading meanwhile
                sock.settimeout(30)
                expected = count + (1 if first else 0)
                lines = 0
                try:
                    while lines < expected and reader.readline():
                        lines += 1
                except ConnectionResetError:  # dropped with its flood unread: the close is a reset
                    pass
                return lines, expected

        def client():
            return flood(), flood(self.line("ping"))

        unauth, auth = self.run_client(client, timeout=120)
        self.assertLess(unauth[0], unauth[1], "the unauthenticated connection was dropped")
        self.assertEqual(auth[0], auth[1], "the authenticated connection got every answer")

    def test_large_response_is_not_dropped_while_the_client_drains_it(self):
        expected = json.dumps({"id": 1, "ok": True, "result": {"data": "x" * BIG}}).encode() + b"\n"

        def client():
            sock, _reader = self.connect(rcvbuf=4096)
            with sock, _reader:
                sock.sendall(self.line("big"))
                started = time.monotonic()
                data = bytearray()
                while not data.endswith(b"\n"):
                    chunk = sock.recv(8192)  # 1024 of them at least, each with its sleep: over a second
                    if not chunk:
                        break
                    data += chunk
                    time.sleep(0.001)  # slow, but steady
                return bytes(data), time.monotonic() - started

        # MAX_PENDING_OUTPUT is the old size bound (64 MiB), scaled down: it must not cut a draining response.
        with mock.patch.multiple(bridge, MAX_PENDING_OUTPUT=1024 * 1024, READ_PAUSE_OUTPUT=64 * 1024,
                                 OUTPUT_STALL_TIMEOUT=0.5, create=True):
            data, elapsed = self.run_client(client, timeout=60)
        self.assertEqual(len(data), len(expected))
        self.assertEqual(data, expected)
        self.assertGreater(elapsed, 0.5, "the drain took longer than the stall timeout")

    def test_refused_connection_gets_its_line_even_after_sending_a_request(self):
        def client():
            a, ra = self.connect()
            with a, ra:
                a.sendall(self.line("ping"))
                ra.readline()
                c, rc = self.connect()
                with c, rc:
                    c.sendall(self.line("ping", rid=2))  # right after connecting, before any answer
                    time.sleep(0.2)  # the bridge has refused it by now
                    return json.loads(rc.readline()), rc.read()

        with mock.patch.object(bridge, "MAX_CONNECTIONS", 1, create=True):
            refused, rest = self.run_client(client)
        self.assertEqual((refused["id"], refused["ok"], refused["error"]["code"]), (None, False, "bad_request"))
        self.assertIn("too many connections", refused["error"]["message"])
        self.assertEqual(rest, b"")
        self.assertEqual(self.calls, [("ping", {})], "the refused request did not run")

    def test_many_lines_in_one_read_are_split_in_linear_time(self):
        def client():
            sock, reader = self.connect()
            with sock, reader:
                started = time.monotonic()
                sock.sendall(b"\n" * (4 * 1024 * 1024) + self.line("ping"))
                resp = json.loads(reader.readline())
                return resp, time.monotonic() - started

        resp, elapsed = self.run_client(client, timeout=120)
        self.assertEqual(resp, {"id": 1, "ok": True, "result": {"version": "test"}})
        self.assertLess(elapsed, 3.0, "blank lines took %.1f s" % elapsed)

    def test_unserializable_result_is_execution_error_and_serving_continues(self):
        def client():
            sock, reader = self.connect()
            with sock, reader:
                sock.sendall(self.line("unserializable"))
                bad = json.loads(reader.readline())
                sock.sendall(self.line("ping", rid=2))
                return bad, json.loads(reader.readline())

        bad, ping = self.run_client(client)
        self.assertEqual((bad["id"], bad["ok"], bad["error"]["code"]), (1, False, "execution_error"))
        self.assertEqual(ping["result"], {"version": "test"})

    def test_stop_removes_file_and_closes_listener(self):
        port = self.bridge.port
        self.bridge.stop()
        self.assertFalse(os.path.exists(self.bridge_file))
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=2).close()
        self.bridge.stop()  # idempotent


if __name__ == "__main__":
    unittest.main()
