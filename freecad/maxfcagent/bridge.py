# SPDX-License-Identifier: LGPL-3.0-only
"""FreeCAD-side bridge server (S8): loopback JSON lines, a per-start token and the bridge file.

The server never runs a thread of its own: whoever owns it calls ``poll()`` from the thread that may
touch FreeCAD (the headless main loop, or a Qt timer on the GUI main thread). Requests are handled one
at a time, in arrival order. FreeCAD is imported only by ``registry_methods()``.
"""

import collections
import json
import os
import secrets
import selectors
import socket
import tempfile

from . import __version__
from .bridge_core import BAD_REQUEST, BridgeProtocol, error_line, make_methods

HOST = "127.0.0.1"
MAX_LINE = 16 * 1024 * 1024  # bytes of one request line with a valid token; more closes the connection
MAX_UNAUTH_LINE = 64 * 1024  # bytes of a request line before a valid token is seen in it
MAX_PENDING_OUTPUT = 64 * 1024 * 1024  # unwritten response bytes of one connection; more drops it
MAX_CONNECTIONS = 16


def bridge_file_path(environ=None):
    """Bridge file lookup (S8): env, then XDG_RUNTIME_DIR, then a per-user temp dir."""
    environ = os.environ if environ is None else environ
    if environ.get("MAXFCAGENT_BRIDGE_FILE"):
        return environ["MAXFCAGENT_BRIDGE_FILE"]
    if environ.get("XDG_RUNTIME_DIR"):
        return os.path.join(environ["XDG_RUNTIME_DIR"], "maxfcagent", "bridge.json")
    return os.path.join(tempfile.gettempdir(), "maxfcagent-%d" % os.getuid(), "bridge.json")


def write_bridge_file(path, info):
    """Write ``info`` as JSON, atomically, to a 0600 file; a missing directory is created 0700."""
    directory = os.path.dirname(os.path.abspath(path))
    try:
        os.makedirs(directory, mode=0o700)
    except FileExistsError:
        st = os.lstat(directory)
        if not os.path.isdir(directory) or os.path.islink(directory) or st.st_uid != os.getuid():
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


def registry_methods(version=__version__):
    """The S8 methods backed by the FreeCAD tool registry."""
    from .tools import build_registry

    return make_methods(build_registry(), version)


class _Connection:
    """Per-connection state: the unfinished input line and the output not yet written."""

    __slots__ = ("inbuf", "scanned", "out", "out_offset", "pending", "closing")

    def __init__(self):
        self.inbuf = bytearray()
        self.scanned = 0  # inbuf[:scanned] has no newline
        self.out = collections.deque()  # response lines; out[0][out_offset:] is still to write
        self.out_offset = 0
        self.pending = 0  # bytes still to write
        self.closing = False  # the peer sent EOF: close once the output is written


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
        for key, events in self._selector.select(timeout):
            if self.running:
                key.data(key, events)

    def stop(self):
        if not self.running:
            return
        self._close_sockets()
        remove_bridge_file(self.bridge_file, self.token)

    def _close_sockets(self):
        for conn in list(self._conns):
            self._drop(conn)
        self._selector.close()
        self._listener.close()
        self._listener = None

    def _accept(self, key, events):
        try:
            conn, _addr = self._listener.accept()
        except OSError:  # nothing to accept after all, or out of descriptors: try again on the next poll
            return
        conn.setblocking(False)
        if len(self._conns) >= MAX_CONNECTIONS:
            try:
                conn.send(error_line(BAD_REQUEST, "too many connections (at most %d); retry later" % MAX_CONNECTIONS))
            except OSError:
                pass
            conn.close()
            return
        self._conns[conn] = _Connection()
        self._selector.register(conn, selectors.EVENT_READ, self._serve)

    def _serve(self, key, events):
        conn = key.fileobj
        if events & selectors.EVENT_WRITE:
            self._flush(conn)
        if events & selectors.EVENT_READ and conn in self._conns:
            self._read(conn)

    def _read(self, conn):
        state = self._conns[conn]
        try:
            chunk = conn.recv(65536)
        except BlockingIOError:
            return
        except OSError:
            chunk = b""
        if not chunk:
            if state.pending:  # answer what was asked before the peer stopped sending
                state.closing = True
                self._selector.modify(conn, selectors.EVENT_WRITE, self._serve)
            else:
                self._drop(conn)
            return
        buf = state.inbuf
        buf += chunk
        small = min(MAX_UNAUTH_LINE, MAX_LINE)
        start = 0
        while True:
            end = buf.find(b"\n", max(start, state.scanned))
            if end < 0:
                break
            if end == start:  # blank line
                start += 1
                continue
            line = bytes(buf[start:end])
            start = end + 1
            if len(line) > small and self._reject_oversized(conn, line):
                return
            if line.strip():
                self._queue(conn, self._protocol.handle_line(line))
                if conn not in self._conns:
                    return
        if start:
            del buf[:start]  # only the unfinished line is kept
        state.scanned = len(buf)
        if len(buf) > small:
            self._reject_oversized(conn, buf)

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
            if state.pending:
                state.closing = True
                self._selector.modify(conn, selectors.EVENT_WRITE, self._serve)
            else:
                self._drop(conn)
        return True

    def _queue(self, conn, data):
        """Write ``data`` after the output already waiting; drop ``conn`` if too much stays unwritten."""
        state = self._conns[conn]
        state.out.append(data)
        state.pending += len(data)
        self._flush(conn)

    def _flush(self, conn):
        state = self._conns[conn]
        try:
            while state.out:
                head = state.out[0]
                sent = conn.send(memoryview(head)[state.out_offset:])
                state.pending -= sent
                state.out_offset += sent
                if state.out_offset < len(head):
                    break
                state.out.popleft()
                state.out_offset = 0
        except BlockingIOError:
            pass
        except OSError:
            self._drop(conn)
            return
        if state.pending > MAX_PENDING_OUTPUT:
            self._drop(conn)  # the client does not read its responses
        elif not state.pending and state.closing:
            self._drop(conn)
        elif not state.closing:
            events = selectors.EVENT_READ | (selectors.EVENT_WRITE if state.pending else 0)
            if self._selector.get_key(conn).events != events:
                self._selector.modify(conn, events, self._serve)

    def _drop(self, conn):
        if self._conns.pop(conn, None) is not None:
            self._selector.unregister(conn)
        conn.close()
