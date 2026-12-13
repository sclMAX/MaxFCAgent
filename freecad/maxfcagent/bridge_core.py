# SPDX-License-Identifier: LGPL-3.0-only
"""Bridge wire protocol (S8) without I/O: parse one JSON line, authenticate, dispatch, answer one line.

Pure Python and FreeCAD-free, so host python can test it. The socket server lives in ``bridge.py``.
"""

import hmac
import json
import re

from .errors import EXECUTION_ERROR, ToolError

UNAUTHORIZED = "unauthorized"
BAD_REQUEST = "bad_request"
UNKNOWN_METHOD = "unknown_method"
TIMEOUT = "timeout"  # the bridge closed a connection whose output went unread too long
DEFAULT_FIND_LIMIT = 10
_TOKEN_FIELD = re.compile(rb'"token"\s*:\s*"([^"\\]{1,256})"')


class BridgeProtocol:
    """Turns request lines into response lines; ``methods`` maps a method name to ``callable(params) -> dict``."""

    def __init__(self, token, methods):
        self._token = token.encode("ascii")
        self.methods = methods

    def has_token(self, data):
        """True if ``data`` (the start of a request line, bytes) carries the right token as a string field."""
        return any(hmac.compare_digest(m.group(1), self._token) for m in _TOKEN_FIELD.finditer(data))

    def handle_line(self, line):
        """One request line (bytes or str) in, one response line (bytes, ending in newline) out.

        Nothing a request triggers escapes: failures become an error response line.
        """
        rid, response = None, None
        try:
            req = json.loads(line.decode("utf-8") if isinstance(line, bytes) else line)
        except (ValueError, RecursionError):  # deep nesting raises RecursionError, before any token check
            response = _error(BAD_REQUEST, "the request is not a UTF-8 JSON object")
        else:
            if isinstance(req, dict) and _valid_id(req.get("id")):
                rid = req["id"]
            try:
                response = self._handle(req)
            except (Exception, SystemExit) as exc:
                response = _error(EXECUTION_ERROR, "the request failed: %s" % _describe(exc))
        try:
            return _line(dict({"id": rid}, **response))
        except (ValueError, TypeError, RecursionError) as exc:  # not JSON: a set, a cycle, too deep, ...
            return error_line(EXECUTION_ERROR, "the result cannot be encoded as JSON: %s" % _describe(exc), rid)

    def _handle(self, req):
        if not isinstance(req, dict):
            return _error(BAD_REQUEST, "the request must be a JSON object")
        if not _valid_id(req.get("id")):
            return _error(BAD_REQUEST, "request.id must be an integer or a string")
        token = req.get("token")
        if not isinstance(token, str) or not hmac.compare_digest(token.encode("utf-8"), self._token):
            return _error(UNAUTHORIZED, "missing or wrong token; read it from the bridge file")
        method = req.get("method")
        if not isinstance(method, str):
            return _error(BAD_REQUEST, "request.method must be a string")
        params = req.get("params")
        if not isinstance(params, dict):
            return _error(BAD_REQUEST, "request.params must be an object")
        func = self.methods.get(method)
        if func is None:
            return _error(UNKNOWN_METHOD, "unknown method %r; methods: %s" % (method, ", ".join(sorted(self.methods))))
        try:
            return {"ok": True, "result": func(params)}
        except ToolError as exc:
            return {"ok": False, "error": exc.to_dict()}
        except (Exception, SystemExit) as exc:
            return _error(EXECUTION_ERROR, "%s failed: %s" % (method, _describe(exc)))


def make_methods(registry, version):
    """The S8 methods mapped onto a registry (``find(query, limit)``, ``call(tool_id, params)``)."""

    def ping(params):
        return {"version": version}

    def find(params):
        query = params.get("query")
        if not isinstance(query, str):
            raise ToolError(BAD_REQUEST, "params.query must be a string")
        limit = params.get("limit", DEFAULT_FIND_LIMIT)
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ToolError(BAD_REQUEST, "params.limit must be an integer >= 1")
        return {"tools": registry.find(query, limit)}

    def call(params):
        tool = params.get("tool")
        if not isinstance(tool, str):
            raise ToolError(BAD_REQUEST, "params.tool must be a string")
        if not isinstance(params.get("params"), dict):
            raise ToolError(BAD_REQUEST, "params.params must be an object")
        return registry.call(tool, params["params"])

    def inspect(params):
        return registry.call("document.inspect", {})

    def screenshot(params):
        return registry.call("view.screenshot", params)

    return {"ping": ping, "find": find, "call": call, "inspect": inspect, "screenshot": screenshot}


def error_line(code, message, rid=None):
    """A complete error response line, for errors found before a request could be parsed."""
    return _line(dict({"id": rid}, **_error(code, message)))


def _line(response):
    try:
        return (json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate (JSON allows "\ud800"): send it escaped
        return (json.dumps(response) + "\n").encode("ascii")


def _describe(exc):
    try:
        return "%s: %s" % (type(exc).__name__, exc)
    except Exception:  # its __str__ failed
        return type(exc).__name__


def _valid_id(rid):
    return isinstance(rid, str) or (isinstance(rid, int) and not isinstance(rid, bool))


def _error(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}
