# SPDX-License-Identifier: LGPL-3.0-only
"""FreeCAD-side bridge server (S8): loopback JSON lines, a per-start token and the bridge file.

The server never runs a thread of its own: whoever owns it calls ``poll()`` from the thread that may
touch FreeCAD (the headless main loop, or a Qt timer on the GUI main thread). Requests are handled one
at a time, in arrival order. FreeCAD is imported only by ``registry_methods()``.
"""

import json
import os
import secrets
import selectors
import socket
import tempfile

from . import __version__
from .bridge_core import BAD_REQUEST, BridgeProtocol, error_line, make_methods

HOST = "127.0.0.1"
MAX_LINE = 16 * 1024 * 1024  # bytes of one request line; more closes the connection
SEND_TIMEOUT = 30.0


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


class Bridge:
    """Listener + bridge file. ``start()``, then ``poll()`` repeatedly from the FreeCAD thread, then ``stop()``."""

    def __init__(self, methods=None, bridge_file=None, version=__version__):
        self.methods = methods
        self.bridge_file = bridge_file or bridge_file_path()
        self.version = version
        self.token = None
        self._listener = None
        self._selector = None
        self._buffers = {}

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
        self._selector.register(fileobj, selectors.EVENT_READ, lambda _key: callback())

    def poll(self, timeout=0):
        """Wait up to ``timeout`` seconds, then accept, read and answer whatever is ready."""
        if not self.running:
            return
        for key, _events in self._selector.select(timeout):
            if self.running:
                key.data(key)

    def stop(self):
        if not self.running:
            return
        self._close_sockets()
        remove_bridge_file(self.bridge_file, self.token)

    def _close_sockets(self):
        for conn in list(self._buffers):
            self._drop(conn)
        self._selector.close()
        self._listener.close()
        self._listener = None

    def _accept(self, key):
        try:
            conn, _addr = self._listener.accept()
        except BlockingIOError:
            return
        conn.settimeout(SEND_TIMEOUT)  # reads only happen when ready; this bounds sendall
        self._buffers[conn] = b""
        self._selector.register(conn, selectors.EVENT_READ, self._read)

    def _read(self, key):
        conn = key.fileobj
        try:
            chunk = conn.recv(65536)
        except OSError:
            chunk = b""
        if not chunk:
            self._drop(conn)
            return
        buffer = self._buffers[conn] + chunk
        while b"\n" in buffer:
            line, buffer = buffer.split(b"\n", 1)
            if line.strip() and not self._send(conn, self._protocol.handle_line(line)):
                return
        if len(buffer) > MAX_LINE:
            self._send(conn, error_line(BAD_REQUEST, "request line longer than %d bytes" % MAX_LINE))
            self._drop(conn)
            return
        self._buffers[conn] = buffer

    def _send(self, conn, data):
        try:
            conn.sendall(data)
            return True
        except OSError:
            self._drop(conn)
            return False

    def _drop(self, conn):
        if self._buffers.pop(conn, None) is not None:
            self._selector.unregister(conn)
        conn.close()
