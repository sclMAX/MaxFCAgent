# SPDX-License-Identifier: LGPL-3.0-only
"""HTTP client for an OpenAI-compatible Chat Completions API (S7, odd/tasks/agent-config.md), without Qt or a
dependency: one streamed request, or the list of models. The calls block: they are for a worker thread, and a
``Cancel`` ends them at any moment from another one.

The key goes only to the provider's own origin, over TLS (plain http only on this computer): no redirect is followed,
and a proxy gets no more than a CONNECT. No exception raised here holds the key, not even in its ``__context__``: a
caught exception's text is taken and the new one raised after its ``except`` block, since ``http.client`` quotes a
header's value in its own. What the server sends is untrusted: its size is limited, and the text of an ApiError may
quote it, so show it as plain text.
"""

import base64
import codecs
import email.utils
import http.client
import json
import re
import socket
import ssl
import threading
import time
import urllib.parse
import urllib.request
from typing import NamedTuple

from ..i18n import translate
from .agents import USER_AGENT
from .keyring_store import KeyStoreError, url_origin

CONNECT_TIMEOUT = 15  # seconds, for each address of the server and each step (TCP, proxy, TLS)
READ_TIMEOUT = 300  # seconds without a byte: a reasoning model may think for minutes before it answers
RETRY_STATUSES = (429, 500, 502, 503)  # the request was not handled; after a 504 it may have been, and charged
RETRY_WAITS = (1, 3)  # seconds before the second and the third try, when the server asks for no other wait
RETRY_AFTER_MAX = 30  # seconds; a server that asks for more is not tried again, so that the user hears of it now
MAX_EVENT = 4 * 1024 * 1024  # bytes of a line, an event or a plain JSON answer: parsed JSON can take 20 times its text
MAX_ANSWER = 64 * 1024 * 1024  # bytes of a whole stream: 128,000 tokens at some 300 bytes of JSON each are 38 MB
MAX_ERROR_BODY = 64 * 1024  # bytes: only its message is shown
MAX_MODELS_BODY = 4 * 1024 * 1024  # bytes: hundreds of models with their descriptions take about 1 MB
MAX_ARGUMENTS = 1024 * 1024  # characters of an answer's tool arguments in all: real calls take kilobytes, and the agent
# parses them on FreeCAD's main thread, where 20 MB froze the window and took 500 MB of memory
MAX_TOOL_CALLS = 128  # in one answer: a few bytes on the wire make a call that takes much more memory
MAX_ANNOTATIONS = 32  # files a server says it read, in one answer: one for each PDF of the conversation
MAX_EXTRA_FIELDS = 8  # other text fields kept from the deltas (reasoning_content); servers send one or two
DETAIL_LENGTH = 300  # characters of a server's error shown to the user

_LOOPBACK = ("localhost", "127.0.0.1", "::1")
_PATH = re.compile(r"[!-~]*")
_HEADER_NAME = re.compile(r"[A-Za-z0-9-]+")
_HEADER_VALUE = re.compile(r"[ -~]+")  # no line break, and no character that is not ASCII
_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_HALF_ESCAPE = re.compile(r"(?:\\{1,8}(?:u[0-9a-f]{0,3})?|%[0-9a-f]?)?", re.IGNORECASE)  # of ``_spellings``, cut short
# Characters of the longest spelling of one character: \\\\\\\\ud83d\\\\\\\\ude00 and a space before it. A space of the secret
# takes no more: 13 for \\\\\\\\u0020, and 13 for the one more there may be beside it
_WIDEST = 27
# The data of a picture or a file of the request, which a server may quote: after its mark, or on its own
_DATA = re.compile(r"(;base64,)[A-Za-z0-9+/=\\.…]+|(?=[a-z0-9+/=]{0,99}[A-Z])[A-Za-z0-9+/=]{100,}")
_MESSAGE_FIELDS = ("role", "content", "tool_calls", "function_call", "annotations")  # the delta's fields that are no other text
# The client's own headers, which a caller cannot replace
_OWN_HEADERS = ("authorization", "proxy-authorization", "host", "user-agent", "accept", "accept-encoding",
                "content-type", "content-length", "transfer-encoding", "connection")
_TRANSPORT_ERRORS = (OSError, http.client.HTTPException, ValueError)


class ApiError(Exception):
    """A request failed. The text is for the user and never holds the key; ``status`` is the HTTP status, or None when
    no answer came."""

    def __init__(self, text, status=None):
        super().__init__(text)
        self.status = status


class Answer(NamedTuple):
    """What ``chat`` returns. ``message`` is the assistant's, ready to be sent back in ``messages``: ``content``,
    ``tool_calls`` when there are any (their arguments are the text received, valid JSON or not) and the delta's other
    text fields. A cancelled one has the text that came, no tool calls and no finish reason."""

    message: dict
    finish_reason: str | None
    usage: dict | None
    cancelled: bool


class _Cancelled(Exception):
    pass


class Cancel:
    """Ends the calls it is given to, from any thread and without blocking it; for good, so one serves a whole turn of
    several requests, and a cancel between two of them is not lost."""

    def __init__(self):
        self._event, self._lock, self._stop = threading.Event(), threading.Lock(), None

    @property
    def cancelled(self):
        return self._event.is_set()

    def cancel(self):
        with self._lock:
            self._event.set()
            if self._stop is not None:
                self._stop()

    def wait(self, seconds):
        """Wait up to ``seconds``; whether it was cancelled."""
        return self._event.wait(seconds)

    def _interrupts(self, stop):
        """``stop`` is what ends the blocking call now under way; called at once when already cancelled."""
        with self._lock:
            self._stop = stop
            if stop is not None and self.cancelled:
                stop()

    def _check(self):
        if self.cancelled:
            raise _Cancelled


def _too_large(status):
    return ApiError(translate("MaxFCAgent", "The server's answer is too large."), status)


def _invalid(status):
    return ApiError(translate("MaxFCAgent", "The server's answer is not one MaxFCAgent understands. Check the "
                                            "provider's address."), status)


def _cut(status):
    return ApiError(translate("MaxFCAgent", "The connection ended before the answer was complete."), status)


def _silent(status):
    return ApiError(translate("MaxFCAgent", "The server sent nothing for %d seconds.") % READ_TIMEOUT, status)


def _json(text):
    """``text`` (bytes) parsed, or None when it is not valid JSON."""
    try:
        return json.loads(text.decode("utf-8-sig", "replace"))
    except (ValueError, RecursionError):
        return None


def _dict(value):
    return value if isinstance(value, dict) else {}


def _text(value):
    return value if isinstance(value, str) else ""


def _content(value):
    """The text of a ``content``: a string, or a list of parts."""
    if isinstance(value, list):
        return "".join(_text(_dict(part).get("text")) for part in value)
    return _text(value)


def _clean(text):
    """``text`` with its lone surrogates replaced by U+FFFD: a strict server refuses them in every later request."""
    return text if text.isascii() else text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _spellings(secret):
    """For each character of ``secret`` that is no space a pattern of the ways JSON, even inside JSON, or a URL writes
    it, or of its bytes read as Latin-1, as ``http.client`` does. A line break in the middle of it is a space by
    then: one more than the secret has there."""
    patterns, spaces = [], 0
    for char in secret:
        if char == " ":
            spaces += 1
            continue
        space = "" if not patterns else r"(?: |\+|%%20|\\{1,8}u0020){0,%d}" % (spaces + 1) if spaces else " ?"
        spaces = 0
        data, units = char.encode("utf-8", "surrogatepass"), char.encode("utf-16-be", "surrogatepass")
        plain = r"\\{1,8}" if char == "\\" else r"\\{0,8}" + re.escape(char)
        if not char.isascii():
            plain += "|" + re.escape("".join(byte for byte in data.decode("latin-1") if byte.isprintable()))
        patterns.append("%s(?:%s|%s|%s)" % (
            space, plain, "".join("%%%02x" % byte for byte in data),
            "".join(r"\\{1,8}u%s" % units[at:at + 2].hex() for at in range(0, len(units), 2))))
    return patterns


def _retry_after(value):
    """Seconds asked for by a ``Retry-After`` header, a number or a date; None without a valid one."""
    value = (value or "").strip()
    if re.fullmatch(r"[0-9]+", value):
        return int(value[:9])  # int() refuses thousands of digits
    try:
        return max(0, email.utils.mktime_tz(email.utils.parsedate_tz(value)) - time.time())
    except (TypeError, ValueError, OverflowError):
        return None


class _Exchange:
    """One HTTP request and its response, which ``cancel`` can interrupt at any point."""

    def __init__(self, client, cancel):
        self._client, self._cancel = client, cancel
        self._connection = self._handle = self.response = self.proxy = None
        self.connected = False  # up to the server, the proxy and TLS steps included

    def start(self, method, path, headers, data):
        """Send the request and wait for the status and the headers. Raises what ``http.client`` does."""
        client = self._client
        host, port = client.host, client.port
        if client.scheme == "https":
            self.proxy = client.proxy()
            connection = http.client.HTTPSConnection(*(self.proxy[:2] if self.proxy else (host, port)),
                                                     timeout=CONNECT_TIMEOUT, context=ssl.create_default_context())
            if self.proxy:
                connection.set_tunnel(host, port, self.proxy[2])
        else:
            connection = http.client.HTTPConnection(host, port, timeout=CONNECT_TIMEOUT)
        self._connection = connection
        connection._create_connection = self._connect  # http.client's own way in: the proxy and TLS steps stay its
        connection.connect()
        self.connected = True
        connection.sock.settimeout(READ_TIMEOUT)
        try:
            connection.request(method, path, data, headers)
        except OSError:
            self._cancel._check()  # else it would wait for an answer: on Windows the cancel may not end that wait
            # The server may have refused the request without reading it all: its answer, if any, is already here
            connection.sock.settimeout(CONNECT_TIMEOUT)
        self.response = connection.getresponse()

    def _connect(self, address, timeout, source_address=None):
        """``socket.create_connection`` in a thread of its own, since neither a name's look-up nor a connection under
        way can be interrupted on every system: a cancel leaves it behind, and it closes what it gets too late."""
        done, lock, outcome, abandoned = threading.Event(), threading.Lock(), [], []

        def run():
            try:
                result = socket.create_connection(address, timeout)
            except (OSError, ValueError) as exc:
                result = exc
            except BaseException as exc:  # whatever it is, the caller is waiting
                result = OSError("%s: %s" % (type(exc).__name__, exc))
            with lock:
                outcome.append(result)
                late = bool(abandoned)
            if late and not isinstance(result, Exception):
                result.close()
            done.set()

        self._cancel._interrupts(done.set)
        threading.Thread(target=run, name="MaxFCAgent API connect", daemon=True).start()
        done.wait()
        with lock:
            if not outcome:
                abandoned.append(True)
                raise _Cancelled
        if isinstance(outcome[0], Exception):
            raise outcome[0]
        try:
            # A second handle of the connection: the TLS layer takes the first one over, also during its handshake
            self._handle = outcome[0].dup()
        except OSError:
            outcome[0].close()
            raise
        self._cancel._interrupts(self._shut_down)
        return outcome[0]

    def _shut_down(self):
        try:
            self._handle.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # the server closed it first

    def read(self):
        """The next bytes of the body as they arrive, ``b""`` at its end; ApiError when it breaks off."""
        self._cancel._check()
        status = self.response.status
        try:
            piece = self.response.read1(65536)
            error = None if piece or not self.response.length else _cut(status)  # Content-Length promised more
        except TimeoutError:
            error = _silent(status)
        except _TRANSPORT_ERRORS:
            error = _cut(status)
        self._cancel._check()  # before the error, which may be the cancel's own
        if error is not None:
            raise error
        return piece

    def read_all(self, limit):
        """The body; ApiError when it has more than ``limit`` bytes."""
        body = bytearray()
        while piece := self.read():
            body += piece
            if len(body) > limit:
                raise _too_large(self.response.status)
        return body

    def read_error(self):
        """What there is of an error's body, up to MAX_ERROR_BODY, and whether it was cut."""
        body, cut = bytearray(), False
        try:
            while len(body) < MAX_ERROR_BODY and (piece := self.read()):
                body += piece
        except ApiError:
            cut = True  # the status alone is worth showing
        return bytes(body[:MAX_ERROR_BODY]), cut or len(body) >= MAX_ERROR_BODY

    def close(self):
        self._cancel._interrupts(None)
        for item in (self.response, self._connection, self._handle):
            if item is not None:
                item.close()


class _Assembly:
    """Puts an answer together from its stream."""

    def __init__(self, on_text, cancel):
        self._on_text, self._cancel = on_text, cancel
        self._content, self._extra = [], {}  # lists of pieces: {field: [text...]}
        self._calls, self._by_index, self._arguments = [], {}, 0  # the last: characters so far
        self._annotations = []
        self._answered = self._finish = self._usage = None

    def answer(self, cancelled=False):
        message = {"role": "assistant", "content": _clean("".join(self._content))}
        message.update((name, _clean("".join(pieces))) for name, pieces in self._extra.items())
        if self._annotations:
            message["annotations"] = self._annotations
        if cancelled:
            return Answer(message, None, self._usage, True)
        if self._calls:
            message["tool_calls"] = [
                # the tool's result must name an id
                {"id": _clean(call["id"]) or "call_%d" % number, "type": "function",
                 "function": {"name": _clean(call["name"]), "arguments": _clean("".join(call["arguments"]))}}
                for number, call in enumerate(self._calls)]
        return Answer(message, self._finish, self._usage, False)

    def read(self, exchange, client):
        """Read the whole stream, or the plain JSON answer some servers give instead."""
        self._status, self._client = exchange.response.status, client
        plain, buffer, searched, total, start = None, bytearray(), 0, 0, b""
        data, size, events = [], 0, False  # the `data:` lines of the event being read
        while True:
            try:
                piece = exchange.read()
            except ApiError:
                if self._finish is None:
                    raise
                piece = b""  # the answer is whole: only the usage or [DONE] is missing
            if not piece:
                break
            total += len(piece)
            if total > MAX_ANSWER:
                raise _too_large(self._status)
            if plain is None:
                piece = (start + piece).lstrip()
                if codecs.BOM_UTF8.startswith(piece):  # nothing so far, or a part of the mark
                    start = piece
                    continue
                piece = piece.removeprefix(codecs.BOM_UTF8)
                plain = piece.startswith(b"{")  # no line of an event stream starts so
            buffer += piece
            while not plain and (end := buffer.find(b"\n", searched)) >= 0:
                line = bytes(buffer[:end]).removesuffix(b"\r")
                del buffer[:end + 1]
                searched = 0
                if line.startswith(b"data:"):
                    events = True
                    data.append(line[5:])
                    size += len(line)
                    if size > MAX_EVENT:
                        raise _too_large(self._status)
                elif line.startswith(b":"):
                    events = True
                elif not line:
                    if self._event(data):
                        return self._complete(True)
                    data, size = [], 0
            searched = len(buffer)
            if searched > MAX_EVENT:
                raise _too_large(self._status)
        if plain:
            self._payload(_json(buffer))
            return self._complete(True)
        if buffer.startswith(b"data:"):
            events = True
            data.append(bytes(buffer[5:]))
        done = self._event(data, last=True)
        if plain is not None and not events:
            raise _invalid(self._status)  # a web page, for example
        return self._complete(done or self._finish is not None)

    def _complete(self, ended):
        if not ended:
            raise _cut(self._status)
        if not self._answered:
            raise _invalid(self._status)

    def _event(self, data, last=False):
        """Take one event; whether it is the end mark. The ``last`` one may be cut short, and is then dropped."""
        text = b"\n".join(data).strip()
        if text == b"[DONE]":
            return True
        if text:
            payload = _json(text)
            if payload is not None or not last:
                self._payload(payload)
        return False

    def _payload(self, payload):
        if not isinstance(payload, dict):
            raise _invalid(self._status)
        if payload.get("error"):
            raise ApiError(translate("MaxFCAgent", "The server reported an error: %s")
                           % self._client.shown(_error_text(payload["error"])), self._status)
        if isinstance(payload.get("usage"), dict):
            self._usage = payload["usage"]
        choices = payload.get("choices")
        for choice in choices if isinstance(choices, list) else ():
            if isinstance(choice, dict) and not choice.get("index"):  # only one answer was asked for
                self._answered = True
                self._delta(_dict(choice.get("delta") or choice.get("message")))
                self._finish = self._finish or _text(choice.get("finish_reason")) or None

    def _delta(self, delta):
        for name, value in delta.items():
            if name in _MESSAGE_FIELDS or not isinstance(value, str) or not value:
                continue
            if name in self._extra or (len(self._extra) < MAX_EXTRA_FIELDS and _FIELD.fullmatch(name)):
                self._extra.setdefault(name, []).append(value)
        # What OpenRouter read in a PDF for a model that cannot: sent back, it does not read and charge for it again
        found = delta.get("annotations")
        for item in found if isinstance(found, list) else ():
            if _dict(item).get("type") == "file" and item not in self._annotations \
                    and len(self._annotations) < MAX_ANNOTATIONS:
                self._annotations.append(item)
        text = _content(delta.get("content"))
        if text:
            self._cancel._check()
            self._content.append(text)
            self._on_text(_clean(text))
        calls = delta.get("tool_calls")
        for part in calls if isinstance(calls, list) else ():
            self._tool_call(_dict(part))

    def _tool_call(self, part):
        function = _dict(part.get("function"))
        index, call_id, name = part.get("index"), _text(part.get("id")), _text(function.get("name"))
        if isinstance(index, int):
            call = self._by_index.get(index)
            if call and name and call_id and call["id"] and call_id != call["id"]:
                call = None  # another call; without a name it goes on with this one, under an id made for each part
        else:  # without an index a new id, or a name without an id, starts another call
            call = self._calls[-1] if self._calls else None
            if call and (call_id != call["id"] if call_id else name):
                call = None
        if call is None:
            if len(self._calls) >= MAX_TOOL_CALLS:
                raise _too_large(self._status)
            call = {"id": "", "name": "", "arguments": []}
            self._calls.append(call)
            if isinstance(index, int):
                self._by_index[index] = call
        call["id"] = call["id"] or call_id
        call["name"] = call["name"] or name
        arguments = function.get("arguments")
        if isinstance(arguments, dict):
            arguments = json.dumps(arguments, ensure_ascii=False)
        self._arguments += len(_text(arguments))
        if self._arguments > MAX_ARGUMENTS:
            raise _too_large(self._status)
        call["arguments"].append(_text(arguments))


def _error_text(error):
    """The message of a payload's ``error``: an object with a ``message``, or the text itself."""
    message = error.get("message") if isinstance(error, dict) else error
    return message if message and isinstance(message, str) else json.dumps(error, ensure_ascii=False)


class ApiClient:
    """A provider: its ``base_url`` (``https://api.example.com/v1``), its key (None for a server without one) and
    ``headers`` to add to each request; one of the client's own (Authorization, Host...) is a ValueError. Raises
    ApiError for an address or a key it refuses.

    ``cancel`` is the ``Cancel`` that can end a call. A busy server (RETRY_STATUSES) or a refused connection is tried
    again, up to twice, before any text is given; nothing else is."""

    def __init__(self, base_url, key=None, headers=None):
        origin, path = self._split(base_url)
        if key and not _HEADER_VALUE.fullmatch(key):
            raise ApiError(translate("MaxFCAgent", "The API key has a character that cannot be sent. Save it again."))
        for name, value in (headers or {}).items():
            if not _HEADER_NAME.fullmatch(name) or name.lower() in _OWN_HEADERS or not _HEADER_VALUE.fullmatch(value):
                raise ValueError("invalid extra header")
        parts = urllib.parse.urlsplit(origin)
        self.scheme, self.host, self.port = parts.scheme, parts.hostname, parts.port
        self.local = self.host in _LOOPBACK  # a server on this computer
        if self.scheme != "https" and not self.local:
            raise ApiError(translate("MaxFCAgent", "The provider's address must start with https://; http:// is only "
                                                   "for a server on this computer (localhost)."))
        self._origin, self._path = origin, path.rstrip("/")
        self._headers = {**(headers or {}), "User-Agent": USER_AGENT, "Accept": "application/json"}
        self._secrets = {}  # what ``shown`` removes, each with its ``_spellings``
        if key:
            self._secrets[key] = _spellings(key)
            self._headers["Authorization"] = "Bearer " + key

    @property
    def server(self):
        """The server as the user knows it: its name, with the port when it is not the usual one."""
        return self._origin.partition("://")[2].removesuffix(":443" if self.scheme == "https" else ":80")

    def chat(self, body, on_text, cancel):
        """POST ``body`` (model, messages, tools...) as a stream. ``on_text(text)`` gets each piece of the answer's
        text, on this thread. Returns an ``Answer``; raises ApiError."""
        data = json.dumps(dict(body, stream=True, stream_options={"include_usage": True})).encode("ascii")
        assembly = _Assembly(on_text, cancel)
        try:
            exchange = self._open("POST", self._path + "/chat/completions", cancel, data)
            try:
                assembly.read(exchange, self)
            finally:
                exchange.close()
            cancel._check()
        except _Cancelled:
            return assembly.answer(cancelled=True)
        return assembly.answer()

    def models(self, cancel, url=None):
        """The ids of the provider's models, or None when cancelled. ``url`` is the list's address when it is not
        ``<base URL>/models``; it must have the same origin. Raises ApiError."""
        path = self._path + "/models"
        if url is not None:
            origin, path = self._split(url)
            if origin != self._origin:
                raise ApiError(translate("MaxFCAgent", "The address of the model list must be on the provider's own "
                                                       "server."))
        try:
            exchange = self._open("GET", path or "/", cancel)
            try:
                payload, status = _json(exchange.read_all(MAX_MODELS_BODY)), exchange.response.status
            finally:
                exchange.close()
            cancel._check()
        except _Cancelled:
            return None
        models = _dict(payload).get("data")
        if not isinstance(models, list):
            raise _invalid(status)
        return [model["id"] for model in models if _text(_dict(model).get("id"))]

    @staticmethod
    def _split(url):
        """(origin, path) of an address, the origin being the one the key was saved for."""
        try:
            origin, problem = url_origin(url), None
        except KeyStoreError as exc:
            problem = str(exc)
        if problem:
            raise ApiError(problem)
        parts = urllib.parse.urlsplit(url)
        if "@" in parts.netloc or "?" in url or "#" in url or not _PATH.fullmatch(parts.path):
            raise ApiError(translate("MaxFCAgent", "The provider's address can have only a server name, a port and a "
                                                   "path, without spaces or accents."))
        return origin, parts.path

    def _open(self, method, path, cancel, data=None):
        """The exchange of a request the server accepted, for the caller to close."""
        headers = dict(self._headers, **({"Content-Type": "application/json"} if data else {}))
        for wait in (*RETRY_WAITS, None):
            cancel._check()
            exchange, accepted, again = _Exchange(self, cancel), False, False
            try:
                try:
                    exchange.start(method, path, headers, data)
                    error = None
                except _TRANSPORT_ERRORS as exc:
                    error, again = self._failure(exc, exchange), isinstance(exc, ConnectionRefusedError)
                cancel._check()
                if error is None:
                    response = exchange.response
                    accepted = 200 <= response.status < 300
                    if accepted:
                        return exchange
                    error = self._refusal(exchange)
                    again = response.status in RETRY_STATUSES
                    asked = _retry_after(response.headers.get("Retry-After"))
                    if asked is not None and wait is not None:
                        wait = asked
            finally:
                if not accepted:
                    exchange.close()
            if not again or wait is None or wait > RETRY_AFTER_MAX:
                raise error
            if cancel.wait(wait):
                raise _Cancelled

    def _failure(self, exc, exchange):
        """The ApiError for ``exc``, raised before an answer came."""
        if exchange.connected:
            if isinstance(exc, TimeoutError):
                return _silent(None)
            if isinstance(exc, (OSError, http.client.IncompleteRead)):
                return _cut(None)
            return _invalid(None)  # no HTTP
        where = self.host
        if exchange.proxy:  # it may be the one to blame
            where += " (proxy %s:%d)" % exchange.proxy[:2]
        if isinstance(exc, TimeoutError):
            return ApiError(translate("MaxFCAgent", "%s did not answer in %d seconds.") % (where, CONNECT_TIMEOUT))
        detail = self.shown(getattr(exc, "verify_message", None) or getattr(exc, "strerror", None) or str(exc)
                            or type(exc).__name__)
        if isinstance(exc, ssl.SSLError):
            return ApiError(translate("MaxFCAgent", "No secure connection to %s (%s).") % (where, detail))
        return ApiError(translate("MaxFCAgent", "Could not connect to %s (%s).") % (where, detail))

    def _refusal(self, exchange):
        """The ApiError for a status that is not a success."""
        response = exchange.response
        location = response.headers.get("Location")
        if 300 <= response.status < 400 and location:
            try:
                host = urllib.parse.urlsplit(urllib.parse.urljoin(self._origin, location)).hostname
            except ValueError:
                host = None
            if host:
                return ApiError(translate("MaxFCAgent", "The server redirects to %s, which MaxFCAgent does not follow. "
                                                        "Correct the provider's address.") % self.shown(host),
                                response.status)
        body, cut = exchange.read_error()
        error = _dict(_json(body)).get("error")
        detail = self.shown(_error_text(error) if error else body.decode("utf-8", "replace"), cut)
        if not detail:
            return ApiError(translate("MaxFCAgent", "The server answered with error %d.") % response.status,
                            response.status)
        return ApiError(translate("MaxFCAgent", "The server answered with error %d: %s") % (response.status, detail),
                        response.status)

    def shown(self, text, cut=False):
        """``text`` fit for the user: without the key in any spelling or an attachment's data, in one line and
        cut short. ``cut``: more followed it, so that it may end with the first part of the key."""
        text = " ".join("".join(char for char in text if char.isprintable() or char.isspace()).split())
        # After that, which could join a secret's parts, and before the text is cut
        for secret, patterns in self._secrets.items():
            if patterns:
                text = re.sub("".join(patterns), "***", text, flags=re.IGNORECASE)
                text = self._without_start(patterns, text, _WIDEST * len(secret)) if cut else text
        text = _DATA.sub(lambda found: (found[1] or "") + "…", text)  # after the key, of which it could leave a part
        return text if len(text) <= DETAIL_LENGTH else text[:DETAIL_LENGTH] + "…"

    @staticmethod
    def _without_start(patterns, text, longest):
        """``text`` without a last part, of up to ``longest`` characters, that is the start of the secret of
        ``patterns``."""
        patterns = [re.compile(pattern, re.IGNORECASE) for pattern in patterns]
        for start in range(max(0, len(text) - longest), len(text)):
            end = start
            for pattern in patterns:
                found = pattern.match(text, end)
                if not found:
                    break
                end = found.end()
            if end > start and _HALF_ESCAPE.fullmatch(text, end):
                return text[:start].rstrip()
        return text

    def proxy(self):
        """The system's proxy for this https:// provider: (host, port, headers for the proxy alone), or None."""
        if self.local or self.host.startswith("127."):
            return None
        address = urllib.request.getproxies().get("https")
        if not address or urllib.request.proxy_bypass("%s:%d" % (self.host, self.port)):
            return None
        try:
            parts = urllib.parse.urlsplit(address if "://" in address else "http://" + address)
            host, port = parts.hostname, parts.port
        except ValueError:
            host = port = None
        # As urllib does, "https://" is taken for a proxy that is itself reached without TLS
        if not host or parts.scheme not in ("http", "https"):
            raise ApiError(translate("MaxFCAgent", "MaxFCAgent cannot use the system's proxy: it must be an http:// "
                                                   "one."))
        headers = {}
        if parts.username is not None:
            if parts.scheme == "https":
                raise ApiError(translate("MaxFCAgent", "MaxFCAgent cannot use the system's https:// proxy: its user "
                                                       "and password would be sent without encryption."))
            user, password = (urllib.parse.unquote(part or "") for part in (parts.username, parts.password))
            encoded = base64.b64encode(("%s:%s" % (user, password)).encode("utf-8")).decode("ascii")
            self._secrets.update((secret, _spellings(secret)) for secret in (encoded, password))
            headers["Proxy-Authorization"] = "Basic " + encoded
        return host, port or (443 if parts.scheme == "https" else 80), headers
