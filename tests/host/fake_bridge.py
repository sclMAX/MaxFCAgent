"""Fake FreeCAD bridge implementing the S8 wire protocol, for host tests.

Used in two ways:
- imported: ``FakeBridge`` is a threaded TCP server that records every request;
- run as a script: ``python3 fake_bridge.py <headless_serve.py path>`` acts as a
  fake ``FreeCADCmd`` for the ``--headless`` mode. It writes its argv and every
  request to ``$MAXFCAGENT_FAKE_LOG`` (JSON lines) and serves until SIGTERM.
  With ``$MAXFCAGENT_FAKE_CRASH_AFTER=<n>`` it exits with code 7 after answering
  n requests, leaving its bridge file behind, like a crashed FreeCAD.
"""

import hmac
import json
import os
import secrets
import signal
import socketserver
import sys
import threading
import time

PNG_B64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="

DEFAULT_RESULTS = {
    "ping": {"version": "fake-0"},
    "find": {"tools": [{"id": "partdesign.pad", "doc": "Pad a sketch.", "input": {"type": "object"}}]},
    "call": {"object": "Pad", "verification": {"recompute": "ok", "invalid": [], "sketches": []}},
    "inspect": {"objects": [{"name": "Body", "type": "PartDesign::Body"}]},
    "screenshot": {"mime": "image/png", "data": PNG_B64, "width": 640, "height": 480},
}


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        bridge = self.server.bridge
        for raw in self.rfile:
            raw = raw.strip()
            if not raw:
                continue
            try:
                req = json.loads(raw.decode("utf-8"))
            except ValueError:
                self._send({"id": None, "ok": False, "error": {"code": "bad_request", "message": "bad json"}})
                continue
            bridge.record(req)
            self._send(bridge.respond(req))
            bridge.answered()

    def _send(self, obj):
        self.wfile.write(json.dumps(obj).encode("utf-8") + b"\n")
        self.wfile.flush()


class _Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


class FakeBridge:
    def __init__(self, bridge_file, token=None, log_path=None):
        self.bridge_file = bridge_file
        self.token = token or secrets.token_hex(16)
        self.log_path = log_path
        self.requests = []
        self.errors = {}  # method -> error object
        self.results = dict(DEFAULT_RESULTS)
        self.delays = {}  # method -> seconds to wait before answering
        self.crash_after = None  # exit the process with code 7 after this many answers
        self._lock = threading.Lock()
        self._server = None

    @property
    def port(self):
        return self._server.server_address[1]

    def start(self, write_file=True):
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.bridge = self
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        if write_file:
            self.write_file()
        return self

    def write_file(self, token=None):
        data = {"port": self.port, "token": token or self.token, "pid": os.getpid(), "version": "fake-0"}
        tmp = self.bridge_file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, self.bridge_file)

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()

    def record(self, req):
        with self._lock:
            self.requests.append(req)
            if self.log_path:
                with open(self.log_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"request": req}) + "\n")

    def answered(self):
        with self._lock:
            if self.crash_after is not None and len(self.requests) >= self.crash_after:
                os._exit(7)

    def respond(self, req):
        time.sleep(self.delays.get(req.get("method"), 0))
        rid = req.get("id")
        token = req.get("token")
        if not isinstance(token, str) or not hmac.compare_digest(token, self.token):
            return {"id": rid, "ok": False, "error": {"code": "unauthorized", "message": "bad token"}}
        method = req.get("method")
        if method in self.errors:
            return {"id": rid, "ok": False, "error": self.errors[method]}
        if method not in self.results:
            return {"id": rid, "ok": False, "error": {"code": "unknown_method", "message": str(method)}}
        return {"id": rid, "ok": True, "result": self.results[method]}


def main(argv):
    log_path = os.environ["MAXFCAGENT_FAKE_LOG"]
    bridge_file = os.environ["MAXFCAGENT_BRIDGE_FILE"]
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"argv": argv, "pid": os.getpid(), "bridge_file": bridge_file}) + "\n")
    # Noise on stdout: the MCP server must keep it off its own stdout.
    print("FreeCAD fake console noise", flush=True)
    done = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: done.set())
    bridge = FakeBridge(bridge_file, log_path=log_path)
    if os.environ.get("MAXFCAGENT_FAKE_CRASH_AFTER"):
        bridge.crash_after = int(os.environ["MAXFCAGENT_FAKE_CRASH_AFTER"])
    bridge.start()
    done.wait()
    bridge.stop()


if __name__ == "__main__":
    main(sys.argv[1:])
