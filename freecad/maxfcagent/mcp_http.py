# SPDX-License-Identifier: LGPL-3.0-only
"""MaxFCAgent's MCP tools over Streamable HTTP, served from inside FreeCAD, so agents need no host python3.

Only for agents that advertise ``mcpCapabilities.http`` (odd/spikes/phase5-http-mcp.md). The MCP messages
are handled by ``mcp/maxfcagent_mcp.py``, the stdio server, loaded as a module: same tools, schemas,
routing and protocol negotiation. Its bridge client runs every tool call through the bridge
(``bridge.py``), so calls reach the registry on the thread that polls the bridge, as over stdio.

The server binds 127.0.0.1 on an ephemeral port, path ``/mcp``, in daemon threads:

- POST takes one JSON-RPC message and answers ``application/json`` (no SSE). Notifications and
  responses get 202 with an empty body; ``initialize`` also gets an ``Mcp-Session-Id`` header.
  Unknown methods, ``server/discover`` among them, get HTTP 200 with JSON-RPC -32601: agents then fall
  back to ``initialize``. Tool calls run one at a time, as over stdio.
- GET (an SSE stream) gets 405, DELETE (end of session) 200.
- Every request needs ``Authorization: Bearer <secret>`` (401), no ``Origin`` header (403, against DNS
  rebinding from a browser), a ``Host`` of 127.0.0.1 or localhost with our port (403) and a body of at
  most ``MAX_BODY`` bytes with a ``Content-Length`` (413, 411).

The secret (``secrets.token_urlsafe(32)``) is per server; it lives only in memory and in the
``session/new`` entry given to the agent. Requests are not logged; only an internal error writes one line (its type and message) to stderr.
"""

import hmac
import importlib.util
import json
import secrets
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .acp.client import MCP_SCRIPT
from .bridge import HOST

PATH = "/mcp"
MAX_BODY = 4 * 1024 * 1024  # bytes of one request body
POLL_INTERVAL = 0.05  # seconds; how long stop() may wait for the serving loop
IDLE_TIMEOUT = 120  # seconds an open connection may stay silent; longer than the agents' keep-alive

_shared = {}
_shared_lock = threading.Lock()


def mcp_module():
    """``mcp/maxfcagent_mcp.py`` as a module, loaded once."""
    with _shared_lock:
        if "module" not in _shared:
            spec = importlib.util.spec_from_file_location("maxfcagent_mcp", MCP_SCRIPT)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _shared["module"] = module
        return _shared["module"]


def start(bridge_file):
    """Serve MCP for the bridge whose bridge file is ``bridge_file``; raises ``OSError`` if it cannot bind."""
    mcp = mcp_module()
    return McpHttpServer(mcp, mcp.BridgeClient(bridge_file), secrets.token_urlsafe(32))


class McpHttpServer:
    """One running server; ``url`` and ``secret`` go into the agent's ``session/new``. ``stop()`` frees the port."""

    def __init__(self, mcp, bridge, secret):
        self.mcp = mcp
        self.bridge = bridge
        self.secret = secret
        self.stopped = False  # set by stop(): connections still open get 503, never the bridge
        self.calls = threading.Lock()
        self._httpd = _Server((HOST, 0), _Handler)
        self._httpd.owner = self
        self.address = self._httpd.server_address
        self.port = self.address[1]
        self.url = "http://%s:%d%s" % (HOST, self.port, PATH)
        self.hosts = {"%s:%d" % (HOST, self.port), "localhost:%d" % self.port}
        self._thread = threading.Thread(target=self._httpd.serve_forever, args=(POLL_INTERVAL,),
                                        name="maxfcagent-mcp-http", daemon=True)
        self._thread.start()

    def stop(self):
        """Stop serving and close the listening socket. A request already running ends on its own; any later
        request on a connection that is still open is refused."""
        self.stopped = True
        httpd, self._httpd = self._httpd, None
        if httpd is None:
            return
        httpd.shutdown()
        httpd.server_close()
        self._thread.join()

    def respond(self, msg):
        """The JSON-RPC response to ``msg``, or None (notification or response)."""
        if isinstance(msg, dict) and msg.get("method") == "tools/call" and "id" in msg:
            with self.calls:
                return self.mcp._respond(self.bridge, msg)
        return self.mcp._respond(self.bridge, msg)


class _Server(ThreadingHTTPServer):
    daemon_threads = True  # stop() never waits for a request that waits on the bridge

    def handle_error(self, request, client_address):
        # A client that drops or stalls the connection is not worth a traceback in FreeCAD's report view.
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = IDLE_TIMEOUT  # idle or slow connections are closed instead of holding a thread forever
    server_version = "MaxFCAgent-MCP"
    sys_version = ""

    def log_message(self, format, *args):  # no access or error log: requests and their headers are never written
        pass

    def do_POST(self):
        owner = self._admitted()
        if owner is None:
            return
        try:
            size = int(self.headers.get("Content-Length"))
        except (TypeError, ValueError):
            size = -1
        if size < 0:
            self._refuse(411, "a Content-Length is required")
            return
        if size > MAX_BODY:
            self._refuse(413, "the request body is over %d bytes" % MAX_BODY)
            return
        raw = self.rfile.read(size)
        if owner.stopped:  # the body may arrive after stop(): still no tool call
            self._refuse(503, "the chat that started this server is closed")
            return
        try:
            msg = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            self._send(400, owner.mcp._error(None, -32700, "Parse error"))
            return
        try:
            resp = owner.respond(msg)
        except Exception as exc:  # the agent gets an answer, and FreeCAD's report view the reason
            print("MaxFCAgent MCP over HTTP: internal error: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
            msg_id = msg.get("id") if isinstance(msg, dict) else None
            self._send(200, owner.mcp._error(msg_id, -32603, "Internal error"))
            return
        if resp is None:
            self._send(202)
            return
        extra = {}
        if isinstance(msg, dict) and msg.get("method") == "initialize" and "result" in resp:
            extra["Mcp-Session-Id"] = secrets.token_urlsafe(16)
        self._send(200, resp, extra)

    def do_GET(self):
        if self._admitted() is not None:
            self._send(405, extra={"Allow": "POST, DELETE"})

    def do_DELETE(self):
        if self._admitted() is not None:
            self._send(200)

    def _admitted(self):
        """The server if the request may proceed; else None, after answering it."""
        owner = self.server.owner
        if owner.stopped:
            self._refuse(503, "the chat that started this server is closed")
        elif (self.headers.get("Host") or "").lower() not in owner.hosts:
            self._refuse(403, "Host not allowed")
        elif self.headers.get("Origin") is not None:
            self._refuse(403, "Origin not allowed")
        elif not hmac.compare_digest((self.headers.get("Authorization") or "").encode("utf-8"),
                                     ("Bearer " + owner.secret).encode("utf-8")):
            self._refuse(401, "missing or wrong bearer token", {"WWW-Authenticate": "Bearer"})
        elif self.path != PATH:
            self._refuse(404, "not found")
        else:
            return owner
        return None

    def _refuse(self, code, reason, extra=None):
        self.close_connection = True  # the body, if any, is left unread
        self._send(code, {"error": reason}, dict(extra or {}, Connection="close"))

    def _send(self, code, body=None, extra=None):
        data = b"" if body is None else json.dumps(body).encode("ascii")
        self.send_response(code)
        if body is not None:
            self.send_header("Content-Type", "application/json")
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
