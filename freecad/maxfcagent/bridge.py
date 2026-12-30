# SPDX-License-Identifier: LGPL-3.0-only
"""FreeCAD-side bridge server (S8): loopback JSON lines, a per-start token and the bridge file.

The server never runs a thread of its own: whoever owns it calls ``poll()`` from the thread that may
touch FreeCAD (the headless main loop, or a Qt timer on the GUI main thread). Requests are handled one
at a time, in arrival order. FreeCAD is imported only by ``registry_methods()``.

Limits on one connection (S3, S14):

- It must complete a line carrying the token within ``AUTH_DEADLINE`` seconds of being accepted, or it
  is closed; idle or stalled peers cannot keep the ``MAX_CONNECTIONS`` slots.
- While more than ``READ_PAUSE_OUTPUT`` bytes of its responses are unwritten, its input is neither read
  nor answered (backpressure); both resume once the output drains below that.
- Before it is authenticated, more than ``MAX_UNAUTH_PENDING_OUTPUT`` unwritten bytes drop it at once.
- After that there is no size bound on the unwritten output, so one large response is never cut while
  the client drains it. The connection is dropped when none of its pending output could be written for
  ``OUTPUT_STALL_TIMEOUT`` seconds. Memory stays bounded by backpressure: at most ``READ_PAUSE_OUTPUT``
  plus one response.
- Deadlines (S15) are checked in every ``poll()``. A connection with a ready event is checked when it is
  served, after its waiting input has been processed: a line delayed by the serving thread's own work
  (another request, or time outside ``poll()``) still authenticates it in time, but a peer cannot dodge a
  deadline by sending (blank lines, lines without the token). Served past its deadline, it is kept only
  while the line it is still sending carries the token near its start.
- A connection dropped by the auth deadline gets an ``unauthorized`` error line, and one dropped by the
  output stall a ``timeout`` error line, written only if that does not block. Every such drop is logged
  with the peer and the reason by ``log()``.

A connection refused by ``MAX_CONNECTIONS`` gets an explanatory line, then the bridge shuts down its
sending side and discards the peer's input for ``REFUSAL_LINGER`` seconds before closing, so the close
does not reset the line away. A peer that keeps sending is closed once the linger is over.

Error codes are the S8 set, plus ``timeout`` for the output-stall drop.
"""

import collections
import json
import os
import secrets
import selectors
import socket
import sys
import tempfile
import time

from . import __version__
from .bridge_core import BAD_REQUEST, TIMEOUT, UNAUTHORIZED, BridgeProtocol, error_line, make_methods

HOST = "127.0.0.1"
MAX_LINE = 16 * 1024 * 1024  # bytes of one request line with a valid token; more closes the connection
MAX_UNAUTH_LINE = 64 * 1024  # bytes of a request line before a valid token is seen in it
MAX_CONNECTIONS = 16
AUTH_DEADLINE = 5.0  # seconds from accept to the first complete line with a valid token
READ_PAUSE_OUTPUT = 1024 * 1024  # unwritten response bytes above which a connection is not read
MAX_UNAUTH_PENDING_OUTPUT = 64 * 1024  # unwritten bytes that drop a connection not yet authenticated
OUTPUT_STALL_TIMEOUT = 30.0  # seconds pending output may go without any byte written before a drop
# Bytes given to one send(). Windows takes the whole of a send while the socket has little waiting, however large it is:
# a big response would seem written with the client not reading, and neither the pause nor the stall drop would act.
MAX_SEND = 1024 * 1024
REFUSAL_LINGER = 1.0  # seconds a refused connection is drained before it is closed


def bridge_file_path(environ=None):
    """Bridge file lookup (S8): env, then XDG_RUNTIME_DIR, then a per-user temp dir. Windows has no
    ``os.getuid`` to check the owner of those two: there it is ``%LOCALAPPDATA%``, by default closed to other users."""
    environ = os.environ if environ is None else environ
    if environ.get("MAXFCAGENT_BRIDGE_FILE"):
        return environ["MAXFCAGENT_BRIDGE_FILE"]
    if not hasattr(os, "getuid"):
        local = environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
        return os.path.join(local, "maxfcagent", "bridge.json")
    if environ.get("XDG_RUNTIME_DIR"):
        return os.path.join(environ["XDG_RUNTIME_DIR"], "maxfcagent", "bridge.json")
    return os.path.join(tempfile.gettempdir(), "maxfcagent-%d" % os.getuid(), "bridge.json")


def write_bridge_file(path, info):
    """Write ``info`` as JSON, atomically, to a 0600 file; a missing directory is created 0700."""
    directory = os.path.dirname(os.path.abspath(path))
    try:
        os.makedirs(directory, mode=0o700)
    except FileExistsError:
        mine = not hasattr(os, "getuid") or os.lstat(directory).st_uid == os.getuid()  # Windows gives no owner
        if not os.path.isdir(directory) or os.path.islink(directory) or not mine:
            raise RuntimeError("bridge directory %s is not a directory owned by this user" % directory) from None
    handle, tmp = tempfile.mkstemp(dir=directory, prefix=".bridge-", suffix=".tmp")  # mode 0600
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as fh:
            json.dump(info, fh)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def remove_bridge_file(path, token):
    """Remove the bridge file if it is still ours (a newer bridge may have replaced it)."""
    try:
        with open(path, encoding="utf-8") as fh:
            if json.load(fh).get("token") != token:
                return
        os.unlink(path)
    except (OSError, ValueError, AttributeError):
        pass


def log(message):
    """Report ``message``: on FreeCAD's console when FreeCAD is loaded (never imported here), else on stderr."""
    try:
        freecad = sys.modules.get("FreeCAD")
        if freecad is not None:
            freecad.Console.PrintWarning(message + "\n")
        else:
            sys.stderr.write(message + "\n")
    except Exception:  # a peer can trigger a log line; reporting it must never break serving
        pass


def registry_methods(version=__version__):
    """The S8 methods backed by the FreeCAD tool registry."""
    from .tools import build_registry

    return make_methods(build_registry(), version)


class _Connection:
    """Per-connection state: the unfinished input line, the output not yet written and its deadlines."""

    __slots__ = ("inbuf", "scanned", "out", "out_offset", "pending", "closing", "auth_deadline", "progress",
                 "peer")

    def __init__(self, now, peer):
        self.peer = peer  # "host:port", for the log
        self.inbuf = bytearray()
        self.scanned = 0  # inbuf[:scanned] has no newline
        self.out = collections.deque()  # response lines; out[0][out_offset:] is still to write
        self.out_offset = 0
        self.pending = 0  # bytes still to write
        self.closing = False  # the peer sent EOF: close once the output is written
        self.auth_deadline = now + AUTH_DEADLINE  # None once a complete line carried the token
        self.progress = now  # when pending output last moved, or started waiting


class Bridge:
    """Listener + bridge file. ``start()``, then ``poll()`` repeatedly from the FreeCAD thread, then ``stop()``.

    Sockets are non-blocking: a slow or silent client never blocks the thread that polls.
    """

    def __init__(self, methods=None, bridge_file=None, version=__version__):
        self.methods = methods
        self.bridge_file = bridge_file or bridge_file_path()
        self.version = version
        self.token = None
        self._listener = None
        self._selector = None
        self._conns = {}
        self._refused = {}  # refused socket -> when to close it
        self._serving = None  # the connection whose request is running

    @property
    def running(self):
        return self._listener is not None

    @property
    def address(self):
        return self._listener.getsockname()

    @property
    def port(self):
        return self.address[1]

    def start(self):
        methods = registry_methods(self.version) if self.methods is None else self.methods
        self.token = secrets.token_hex(32)
        self._protocol = BridgeProtocol(self.token, methods)
        self._selector = selectors.DefaultSelector()
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            self._listener.bind((HOST, 0))
            self._listener.listen(16)
            self._listener.setblocking(False)
            self._selector.register(self._listener, selectors.EVENT_READ, self._accept)
            write_bridge_file(
                self.bridge_file, {"port": self.port, "token": self.token, "pid": os.getpid(), "version": self.version}
            )
        except BaseException:
            self._close_sockets()
            raise
        return self

    def add_reader(self, fileobj, callback):
        """Also watch ``fileobj``; ``callback()`` runs from ``poll()`` when it is readable."""
        self._selector.register(fileobj, selectors.EVENT_READ, lambda _key, _events: callback())

    def poll(self, timeout=0):
        """Wait up to ``timeout`` seconds, then accept, read, answer and write whatever is ready."""
        if not self.running:
            return
        ready = self._selector.select(timeout)
        self._expire({key.fileobj for key, _events in ready})
        for key, events in ready:
            if self.running:
                key.data(key, events)

    def client_gone(self):
        """Whether the client whose request is running closed its connection, as the MCP server does when it gives a
        call up; False with no request running. A client that only ended its sending side looks the same, though it
        still gets its answer. It reads and closes nothing: a close behind requests not read yet is not seen."""
        if self._serving is None:
            return False
        try:
            return not self._serving.recv(1, socket.MSG_PEEK)
        except BlockingIOError:  # nothing to read: it waits
            return False
        except OSError:
            return True

    def stop(self):
        if not self.running:
            return
        self._close_sockets()
        remove_bridge_file(self.bridge_file, self.token)

    def _close_sockets(self):
        for conn in list(self._conns):
            self._drop(conn)
        for sock in list(self._refused):
            self._close_refused(sock)
        self._selector.close()
        self._listener.close()
        self._listener = None

    def _expire(self, ready):
        """Close what is past a deadline, except the sockets in ``ready``: they are checked when served."""
        now = time.monotonic()
        for sock, deadline in list(self._refused.items()):
            if now >= deadline and sock not in ready:
                self._close_refused(sock)
        for conn, state in list(self._conns.items()):
            if conn in ready:
                continue
            if state.auth_deadline is not None and now >= state.auth_deadline:
                self._expel_unauthenticated(conn)
            elif state.pending and now - state.progress >= OUTPUT_STALL_TIMEOUT:
                self._expel(conn, TIMEOUT, "no response byte could be written for %g s" % OUTPUT_STALL_TIMEOUT)

    def _expel_unauthenticated(self, conn):
        self._expel(conn, UNAUTHORIZED, "no line with a valid token within %g s of connecting" % AUTH_DEADLINE)

    def _expel(self, conn, code, reason):
        """Log ``reason``, send it as an error line after the output (only if that does not block), drop ``conn``."""
        log("MaxFCAgent bridge: closing the connection from %s: %s" % (self._conns[conn].peer, reason))
        self._queue(conn, error_line(code, reason + "; closing the connection"))
        self._drop(conn)

    def _accept(self, key, events):
        try:
            conn, addr = self._listener.accept()
        except OSError:  # nothing to accept after all, or out of descriptors: try again on the next poll
            return
        conn.setblocking(False)
        if len(self._conns) >= MAX_CONNECTIONS:
            self._refuse(conn)
            return
        self._conns[conn] = _Connection(time.monotonic(), "%s:%d" % addr[:2])
        self._selector.register(conn, selectors.EVENT_READ, self._serve)

    def _refuse(self, conn):
        """Send the refusal line, end our side, and drain the peer briefly so the close does not reset it."""
        try:
            conn.send(error_line(BAD_REQUEST, "too many connections (at most %d); retry later" % MAX_CONNECTIONS))
            conn.shutdown(socket.SHUT_WR)
        except OSError:
            conn.close()
            return
        if len(self._refused) >= MAX_CONNECTIONS:  # bound the descriptors that refused peers hold
            conn.close()
            return
        self._refused[conn] = time.monotonic() + REFUSAL_LINGER
        self._selector.register(conn, selectors.EVENT_READ, self._drain_refused)

    def _drain_refused(self, key, events):
        sock = key.fileobj
        if sock not in self._refused:
            return
        try:
            if sock.recv(65536) and time.monotonic() < self._refused[sock]:
                return  # discarded; keep draining until EOF or the linger ends
        except BlockingIOError:
            return
        except OSError:
            pass
        self._close_refused(sock)

    def _close_refused(self, sock):
        del self._refused[sock]
        self._selector.unregister(sock)
        sock.close()

    def _serve(self, key, events):
        conn = key.fileobj
        if conn not in self._conns:
            return
        if events & selectors.EVENT_WRITE:
            self._flush(conn)
            if conn in self._conns:
                self._process(conn)  # answer the lines held back while the output was above the pause
        if events & selectors.EVENT_READ and conn in self._conns:
            self._read(conn)
        if conn in self._conns and self._auth_overdue(self._conns[conn]):
            self._expel_unauthenticated(conn)

    def _auth_overdue(self, state):
        """True if ``state`` is past its auth deadline and the line it is still sending has no token."""
        if state.auth_deadline is None or time.monotonic() < state.auth_deadline:
            return False
        return not self._protocol.has_token(bytes(state.inbuf[:min(MAX_UNAUTH_LINE, MAX_LINE)]))

    def _read(self, conn):
        state = self._conns[conn]
        try:
            chunk = conn.recv(65536)
        except BlockingIOError:
            return
        except OSError:
            chunk = b""
        if not chunk:  # answer what was asked before the peer stopped sending, then close
            state.closing = True
            self._update(conn)
            return
        state.inbuf += chunk
        self._process(conn)

    def _process(self, conn):
        """Answer the complete lines in the input buffer, in order, while the output is below the pause."""
        state = self._conns[conn]
        if state.closing:
            return
        buf = state.inbuf
        small = min(MAX_UNAUTH_LINE, MAX_LINE)
        start = 0
        paused = True
        while state.pending <= READ_PAUSE_OUTPUT:
            end = buf.find(b"\n", max(start, state.scanned))
            if end < 0:
                paused = False
                break
            if end == start:  # blank line
                start += 1
                continue
            line = bytes(buf[start:end])
            start = end + 1
            if len(line) > small and self._reject_oversized(conn, line):
                return
            if state.auth_deadline is not None and self._protocol.has_token(line[:small]):
                state.auth_deadline = None
            if line.strip():
                self._serving = conn
                try:
                    response = self._protocol.handle_line(line)
                finally:
                    self._serving = None
                self._queue(conn, response)
                if conn not in self._conns:
                    return
        if start:
            del buf[:start]  # only the lines not answered yet are kept
        state.scanned = 0 if paused else len(buf)
        if not paused and len(buf) > small and self._reject_oversized(conn, buf):
            return
        self._update(conn)

    def _reject_oversized(self, conn, data):
        """Answer bad_request and drop ``conn`` if the request line ``data`` passes its cap; True if so."""
        small = min(MAX_UNAUTH_LINE, MAX_LINE)
        if len(data) > MAX_LINE:
            message = "request line longer than %d bytes" % MAX_LINE
        elif len(data) > small and not self._protocol.has_token(bytes(data[:small])):
            message = "request line longer than %d bytes without a valid token near its start" % small
        else:
            return False
        self._queue(conn, error_line(BAD_REQUEST, message))
        if conn in self._conns:
            state = self._conns[conn]
            state.inbuf.clear()
            state.closing = True
            self._update(conn)
        return True

    def _queue(self, conn, data):
        """Write ``data`` after the output already waiting."""
        state = self._conns[conn]
        if not state.pending:
            state.progress = time.monotonic()
        state.out.append(data)
        state.pending += len(data)
        self._flush(conn)

    def _flush(self, conn):
        state = self._conns[conn]
        before = state.pending
        try:
            while state.out:
                head = state.out[0]
                piece = memoryview(head)[state.out_offset:state.out_offset + MAX_SEND]
                sent = conn.send(piece)
                state.pending -= sent
                state.out_offset += sent
                if sent < len(piece):
                    break
                if state.out_offset == len(head):
                    state.out.popleft()
                    state.out_offset = 0
        except BlockingIOError:
            pass
        except OSError:
            self._drop(conn)
            return
        if state.pending < before:
            state.progress = time.monotonic()
        if state.auth_deadline is not None and state.pending > MAX_UNAUTH_PENDING_OUTPUT:
            self._drop(conn)  # not authenticated and not reading its answers
            return
        self._update(conn)

    def _update(self, conn):
        """Close a finished connection, or watch it for reading (unless paused or closing) and pending output."""
        state = self._conns[conn]
        if state.closing and not state.pending:
            self._drop(conn)
            return
        events = 0 if state.closing or state.pending > READ_PAUSE_OUTPUT else selectors.EVENT_READ
        if state.pending:
            events |= selectors.EVENT_WRITE
        if self._selector.get_key(conn).events != events:
            self._selector.modify(conn, events, self._serve)

    def _drop(self, conn):
        if self._conns.pop(conn, None) is not None:
            self._selector.unregister(conn)
        conn.close()
