# SPDX-License-Identifier: LGPL-3.0-only
"""S7 HTTP client of the native agent (freecad/maxfcagent/chat/api_client.py): host python, no FreeCAD, no Qt.

A real HTTP server on 127.0.0.1 gives scripted answers. Every connection goes through ``ApiTestCase.dial``, which
refuses any other address, so no test reaches the network; the https:// tests and the proxy ones are led to the
loopback server there. A chunk of a chunked answer is one read of the client, so the split points are exact."""

import email.utils
import json
import os
import socket
import ssl
import sys
import threading
import time
import traceback
import unittest
import urllib.parse
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from freecad.maxfcagent.chat import api_client  # noqa: E402
from freecad.maxfcagent.chat.api_client import ApiClient, ApiError, Cancel  # noqa: E402

KEY = 'sk-"quo\\ted"/1234567890'  # its JSON, repr and URL forms are all different
BODY = {"model": "m", "messages": [{"role": "user", "content": "añ"}]}
PROMPT = 2  # seconds: a cancel must end a call well before any time-out, on a slow machine too
PATIENCE = 20  # seconds before a stuck test gives up
CUT = "The connection ended before the answer was complete."
INVALID = "The server's answer is not one MaxFCAgent understands. Check the provider's address."
TOO_LARGE = "The server's answer is too large."
create_connection = socket.create_connection


def head(status="200 OK", kind="text/event-stream", *headers):
    return ("HTTP/1.1 %s\r\nContent-Type: %s\r\n%s\r\n" % (
        status, kind, "".join(h + "\r\n" for h in headers))).encode("latin-1")


def chunks(*pieces):
    return b"".join(b"%x\r\n%s\r\n" % (len(p), p) for p in pieces)


def chunked(*pieces, status="200 OK", kind="text/event-stream"):
    return head(status, kind, "Transfer-Encoding: chunked") + chunks(*pieces) + b"0\r\n\r\n"


def full(body, status="200 OK", kind="application/json", *headers):
    if not isinstance(body, bytes):
        body = json.dumps(body).encode()
    return head(status, kind, "Content-Length: %d" % len(body), *headers) + body


def event(payload):
    return b"data: " + json.dumps(payload).encode() + b"\n\n"


def delta(finish=None, **fields):
    return event({"choices": [{"index": 0, "delta": fields, "finish_reason": finish}]})


def tool(**fields):
    return delta(tool_calls=[fields])


DONE = b"data: [DONE]\n\n"
OK = chunked(delta(content="ok"), delta("stop"), DONE)


class Server:
    """Answers each connection with the next of ``replies``: bytes, or a function of (server, connection)."""

    def __init__(self, *replies):
        self.replies, self.requests, self.reached = list(replies), [], threading.Event()
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while True:
            try:
                connection = self.listener.accept()[0]
            except OSError:
                return
            with connection:
                connection.settimeout(PATIENCE)
                try:
                    self.answer(connection)
                except OSError:
                    pass  # the client left

    def answer(self, connection):
        reply = self.replies.pop(0) if self.replies else b""
        if callable(reply):
            reply(self, connection)
            return
        self.requests.append(self.request(connection))
        connection.sendall(reply)

    @staticmethod
    def request(connection):
        data = b""
        while b"\r\n\r\n" not in data:
            piece = connection.recv(65536)
            if not piece:
                return data
            data += piece
        top, _, body = data.partition(b"\r\n\r\n")
        length = next((int(line.split(b":")[1]) for line in top.split(b"\r\n")
                       if line.lower().startswith(b"content-length:")), 0)
        body = bytearray(body)  # which grows in place: some requests have 32 MB
        while len(body) < length:
            piece = connection.recv(65536)
            if not piece:
                break
            body += piece
        return top + b"\r\n\r\n" + bytes(body)

    def close(self):
        try:
            self.listener.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.listener.close()
        self.thread.join(PATIENCE)


def hold(data):
    """Send ``data``, tell the test and stay silent until the client leaves."""
    def reply(server, connection):
        server.requests.append(server.request(connection))
        connection.sendall(data)
        server.reached.set()
        connection.recv(1)
    return reply


class PlainContext:
    """In place of the TLS context: no encryption, so that the loopback server can answer an https:// address."""
    verify_mode, check_hostname = ssl.CERT_REQUIRED, True  # Python 3.11's HTTPSConnection reads them

    def __init__(self, error=None):
        self.names, self.error = [], error

    def wrap_socket(self, sock, server_hostname):
        self.names.append(server_hostname)
        if self.error:
            raise self.error
        return sock


class RecordingCancel(Cancel):
    """Notes the waits between tries instead of waiting."""

    def __init__(self):
        super().__init__()
        self.waits = []

    def wait(self, seconds):
        self.waits.append(seconds)
        return self.cancelled


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.dialled, self.route = [], {}
        environ = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
        for patch in (mock.patch.object(socket, "create_connection", self.dial),
                      mock.patch.dict(os.environ, environ, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def dial(self, address, timeout=None, source_address=None, **_):
        self.dialled.append((address, timeout))
        address = self.route.get(address, address)
        if address[0] not in ("127.0.0.1", "localhost", "::1"):
            raise AssertionError("a test would reach the network: %s" % (address,))
        return create_connection(address, timeout)

    def serve(self, *replies):
        server = Server(*replies)
        self.addCleanup(server.close)
        return server

    def client(self, server, key=KEY, **options):
        return ApiClient("http://127.0.0.1:%d/v1" % server.port, key, **options)

    def ask(self, *replies, body=BODY):
        """The answer to one request and the text deltas."""
        texts = []
        answer = self.client(self.serve(*replies)).chat(body, texts.append, Cancel())
        self.assertFalse(answer.cancelled)
        return answer, texts

    def assert_no_key(self, error):
        """Neither its text nor what a traceback prints, the exceptions it hides included, holds the key."""
        shown = []
        while error is not None:
            shown += [str(error), repr(error), repr(vars(error)), "".join(traceback.format_exception(error))]
            error = error.__cause__ or error.__context__
        for form in (KEY, json.dumps(KEY)[1:-1], repr(KEY)[1:-1], "1234567890"):
            self.assertNotIn(form, "".join(shown))

    def refused(self, call, *args):
        with self.assertRaises(ApiError) as caught:
            call(*args)
        self.assert_no_key(caught.exception)
        return str(caught.exception), caught.exception.status

    def fails(self, *replies, cancel=None):
        """(text, status) of the error of one request, which must not wait for a time-out of 15 s or more."""
        self.texts, start = [], time.monotonic()
        client = self.client(self.serve(*replies))
        error = self.refused(client.chat, BODY, self.texts.append, cancel or RecordingCancel())
        self.assertLess(time.monotonic() - start, PATIENCE / 4)
        return error


class RequestTests(ApiTestCase):
    def sent(self, client, server):
        client.chat(BODY, lambda text: None, Cancel())
        top, _, body = server.requests[-1].partition(b"\r\n\r\n")
        line, *headers = top.decode("latin-1").split("\r\n")
        return line, {name.lower(): value for name, value in (h.split(": ", 1) for h in headers)}, json.loads(body)

    def test_the_request_is_the_callers_body_as_a_stream(self):
        server, before = self.serve(OK), json.dumps(BODY)
        line, headers, body = self.sent(self.client(server, headers={"x-opencode-session": "s1"}), server)
        self.assertEqual(line, "POST /v1/chat/completions HTTP/1.1")
        self.assertEqual(body, dict(BODY, stream=True, stream_options={"include_usage": True}))
        self.assertEqual(json.dumps(BODY), before)
        self.assertEqual((headers["authorization"], headers["user-agent"], headers["content-type"],
                          headers["x-opencode-session"], headers["host"]),
                         ("Bearer " + KEY, "MaxFCAgent", "application/json", "s1", "127.0.0.1:%d" % server.port))

    def test_a_provider_without_a_key_sends_no_authorization(self):
        for key in (None, ""):
            server = self.serve(OK)
            self.assertNotIn("authorization", self.sent(self.client(server, key), server)[1])

    def test_a_slash_at_the_end_of_the_address_is_not_doubled(self):
        server = self.serve(OK)
        client = ApiClient("http://127.0.0.1:%d/v1/" % server.port)
        self.assertEqual(self.sent(client, server)[0], "POST /v1/chat/completions HTTP/1.1")

    def test_a_header_of_the_client_or_a_broken_one_is_refused(self):
        for name, value in (("Authorization", "x"), ("HOST", "x"), ("User-Agent", "x"), ("Content-Length", "1"),
                            ("a b", "x"), ("a\r\nHost", "x"), ("a", "x\r\nHost: y"), ("a", "ñ")):
            with self.assertRaises(ValueError, msg=name):
                ApiClient("https://api.example.com/v1", KEY, {name: value})

    def test_a_key_no_header_can_carry_is_refused_without_showing_it(self):
        for char in ("\n", "\r", "\0", "ñ"):
            self.assertEqual(self.refused(ApiClient, "https://api.example.com/v1", KEY + char)[0],
                             "The API key has a character that cannot be sent. Save it again.")


    def test_the_server_as_it_is_shown(self):
        for url, shown in (("https://API.example.com/v1", "api.example.com"),
                           ("https://api.example.com:443/v1", "api.example.com"),
                           ("https://api.example.com:8443", "api.example.com:8443"),
                           ("http://localhost:11434/v1", "localhost:11434"), ("http://[::1]:80/v1", "[::1]")):
            self.assertEqual(ApiClient(url, KEY).server, shown)


class StreamTests(ApiTestCase):
    def test_text_arrives_as_it_comes_and_whole_at_the_end(self):
        usage = {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}
        answer, texts = self.ask(chunked(
            delta(role="assistant", content=""), delta(content="Hola "), delta(content="ñandú 🦤"), delta("stop"),
            event({"choices": [], "usage": usage}), DONE))
        self.assertEqual(texts, ["Hola ", "ñandú 🦤"])
        self.assertEqual(answer.message, {"role": "assistant", "content": "Hola ñandú 🦤"})
        self.assertEqual((answer.finish_reason, answer.usage), ("stop", usage))

    def test_a_delta_is_given_before_the_next_one_is_sent(self):
        got = threading.Event()

        def reply(server, connection):
            server.request(connection)
            connection.sendall(head() + delta(content="a"))
            connection.sendall((delta("stop") if got.wait(PATIENCE) else b"") + DONE)

        answer = self.client(self.serve(reply)).chat(BODY, lambda text: got.set(), Cancel())
        self.assertEqual(answer.finish_reason, "stop")

    def test_any_split_of_the_bytes_gives_the_same_answer(self):
        stream = (": hi\r\n\r\ndata:" + json.dumps({"choices": [{"delta": {"content": "ñ🦤"}}]}, ensure_ascii=False)
                  + "\r\n\r\ndata: " + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}]})
                  + "\r\n\r\ndata: [DONE]\r\n\r\n").encode()
        for size in (1, 2, 3, 7, len(stream)):
            answer, texts = self.ask(chunked(*(stream[i:i + size] for i in range(0, len(stream), size))))
            self.assertEqual((texts, answer.finish_reason), (["ñ🦤"], "stop"), size)

    def test_what_real_servers_send_is_tolerated(self):
        usage = {"total_tokens": 9}
        answer, texts = self.ask(chunked(
            b": OPENROUTER PROCESSING\n\n", b"event: message\nid: 1\nretry: 5\n", delta(content="a"), b"data:\n\n",
            event({"id": "x"}), event({"choices": None}), event({"choices": [{"delta": None}]}),
            b'data: {"choices": [{"delta":\ndata: {"content": "b"}}]}\n\n',  # one event in two lines
            event({"choices": [{"index": 1, "delta": {"content": "another answer"}}]}),
            delta("stop"), event({"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": usage}), DONE))
        self.assertEqual((texts, answer.finish_reason, answer.usage), (["a", "b"], "stop", usage))

    def test_a_missing_done_is_no_error_after_the_finish_reason(self):
        ends = {"chunked": chunked(delta(content="a"), delta("stop")),
                "closed": head() + delta(content="a") + delta("stop"),
                "no blank line": head() + delta(content="a") + delta("stop").rstrip(),
                "cut chunk": head("200 OK", "text/event-stream", "Transfer-Encoding: chunked")
                + chunks(delta(content="a") + delta("stop")) + b"40\r\ndata"}
        for name, reply in ends.items():
            with self.subTest(name):
                answer, texts = self.ask(reply)
                self.assertEqual((texts, answer.finish_reason), (["a"], "stop"))

    def test_nothing_after_done_is_read(self):
        server = self.serve(hold(head() + delta(content="a") + DONE + delta(content="b")))
        answer = self.client(server).chat(BODY, lambda text: None, Cancel())
        self.assertEqual(answer.message["content"], "a")

    def test_tool_calls_are_joined_by_index(self):
        answer, texts = self.ask(chunked(
            tool(index=0, id="c0", type="function", function={"name": "run", "arguments": ""}),
            tool(index=1, id="c1", function={"name": "search", "arguments": '{"q"'}),
            tool(index=0, function={"arguments": '{"a": '}), tool(index=1, function={"arguments": ': "ñ"}'}),
            tool(index=0, id="c0", function={"name": "run", "arguments": "1}"}),
            delta("tool_calls"), DONE))
        self.assertEqual((texts, answer.finish_reason), ([], "tool_calls"))
        self.assertEqual(answer.message, {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c0", "type": "function", "function": {"name": "run", "arguments": '{"a": 1}'}},
            {"id": "c1", "type": "function", "function": {"name": "search", "arguments": '{"q": "ñ"}'}}]})

    def test_a_used_index_with_a_new_id_starts_another_call(self):
        answer, _ = self.ask(chunked(
            tool(index=0, id="a", function={"name": "f", "arguments": '{"x"'}),
            tool(index=0, function={"arguments": ": 1}"}),
            tool(index=0, id="b", function={"name": "g", "arguments": '{"y"'}),
            tool(index=0, function={"arguments": ": 2}"}),
            delta("tool_calls"), DONE))
        self.assertEqual([(c["id"], c["function"]["name"], c["function"]["arguments"])
                          for c in answer.message["tool_calls"]], [("a", "f", '{"x": 1}'), ("b", "g", '{"y": 2}')])

    def test_a_new_id_that_names_no_function_goes_on_with_the_call(self):
        answer, _ = self.ask(chunked(
            tool(index=0, id="a", function={"name": "f", "arguments": '{"x"'}),
            tool(index=0, id="b", function={"arguments": ": "}), tool(index=0, id="c", function={"arguments": "1}"}),
            delta("tool_calls"), DONE))
        self.assertEqual(answer.message["tool_calls"], [
            {"id": "a", "type": "function", "function": {"name": "f", "arguments": '{"x": 1}'}}])

    def test_tool_calls_without_an_index(self):
        def calls(*parts):
            answer = self.ask(chunked(*(tool(**part) for part in parts), delta("tool_calls"), DONE))[0]
            return [(c["id"], c["function"]["name"], c["function"]["arguments"])
                    for c in answer.message["tool_calls"]]

        self.assertEqual(calls({"id": "a", "function": {"name": "f", "arguments": '{"x"'}},
                               {"function": {"arguments": ": 1}"}},
                               {"id": "b", "function": {"name": "f", "arguments": "{}"}}),
                         [("a", "f", '{"x": 1}'), ("b", "f", "{}")])
        # Neither index nor id, and the arguments as an object: each is a whole call, and gets an id to answer it
        self.assertEqual(calls({"function": {"name": "f", "arguments": {"x": 1}}},
                               {"function": {"name": "g", "arguments": "{}"}}),
                         [("call_0", "f", '{"x": 1}'), ("call_1", "g", "{}")])

    def test_the_arguments_of_an_answer_are_limited_in_all(self):
        self.assertEqual(api_client.MAX_ARGUMENTS, 1024 * 1024)
        parts = [tool(index=i % 2, id="c%d" % (i % 2), function={"name": "f", "arguments": "x" * 25}) for i in range(5)]
        with mock.patch.object(api_client, "MAX_ARGUMENTS", 100):
            answer, _ = self.ask(chunked(*parts[:4], delta("tool_calls"), DONE))
            self.assertEqual([len(c["function"]["arguments"]) for c in answer.message["tool_calls"]], [50, 50])
            self.assertEqual(self.fails(chunked(*parts, delta("tool_calls"), DONE)), (TOO_LARGE, 200))

    def test_a_lone_surrogate_is_replaced(self):
        answer, texts = self.ask(chunked(
            delta(content="a\ud83d", reasoning_content="r\udc00"), delta(content="\ude00b\ud83d"),
            tool(index=0, id="i\ud83d", function={"name": "n\ud83d", "arguments": '{"x": "\ud83d"}'}),
            tool(index=1, id="j", function={"name": "n", "arguments": {"x": "\ud83d"}}),
            delta("tool_calls"), DONE))
        self.assertEqual(answer.message, {
            "role": "assistant", "content": "a😀b\ufffd", "reasoning_content": "r\ufffd", "tool_calls": [
                {"id": "i\ufffd", "type": "function", "function": {"name": "n\ufffd", "arguments": '{"x": "\ufffd"}'}},
                {"id": "j", "type": "function", "function": {"name": "n", "arguments": '{"x": "\ufffd"}'}}]})
        "".join(texts).encode("utf-8")

    def test_content_as_a_list_of_parts_gives_its_text(self):
        parts = [{"type": "text", "text": "Hel"}, {"type": "image_url"}, None, {"type": "text", "text": "lo"}]
        for reply in (chunked(delta(content=parts), delta("stop"), DONE),
                      full({"choices": [{"message": {"content": parts}, "finish_reason": "stop"}]})):
            answer, texts = self.ask(reply)
            self.assertEqual((answer.message["content"], texts), ("Hello", ["Hello"]))

    def test_a_byte_order_mark_loses_nothing(self):
        mark = b"\xef\xbb\xbf"
        stream = mark + delta(content="a") + delta(content="b") + delta("stop") + DONE
        plain = {"choices": [{"message": {"content": "ab"}, "finish_reason": "stop"}]}
        for reply in (chunked(stream), chunked(stream[:1], stream[1:3], stream[3:]),
                      full(mark + json.dumps(plain).encode())):
            self.assertEqual(self.ask(reply)[0].message["content"], "ab")
        self.assertEqual(self.fails(full(mark + b'{"error": {"message": "no"}}', "400 X"))[0],
                         "The server answered with error 400: no")

    def test_other_text_of_the_delta_is_kept_and_bounded(self):
        many = {"field_%d" % i: "x" for i in range(100)}
        answer, texts = self.ask(chunked(
            delta(reasoning_content="think"), delta(reasoning_content="ing", audio={"no": "text"}),
            delta(content="a", **{"bad name": "x", "n" * 100: "x"}), delta(**many), delta("stop"), DONE))
        self.assertEqual((texts, answer.message["reasoning_content"]), (["a"], "thinking"))
        extra = set(answer.message) - {"role", "content"}
        self.assertEqual(len(extra), api_client.MAX_EXTRA_FIELDS)
        self.assertFalse({"audio", "bad name", "n" * 100} & extra)

    def test_the_annotations_of_a_file_are_kept(self):
        """OpenRouter reads a PDF for the model and charges for it, but not again when it gets these back."""
        file = {"type": "file", "file": {"hash": "h", "name": "a.pdf", "content": [{"type": "text", "text": "x"}]}}
        other = {"type": "url_citation", "url_citation": {"url": "https://a"}}
        many = [dict(file, number=n) for n in range(100)]
        for deltas, kept in (([[file]], [file]), ([[file, other], [file]], [file]), ([[other]], None), (["x"], None),
                             ([[None, 1, "x"]], None), ([many], many[:api_client.MAX_ANNOTATIONS])):
            with self.subTest(deltas=str(deltas)[:60]):
                answer, _ = self.ask(chunked(delta(content="a"), *(delta(annotations=d) for d in deltas),
                                             delta("stop"), DONE))
                self.assertEqual(answer.message.get("annotations"), kept)

    def test_a_plain_json_answer_to_a_streamed_request(self):
        message = {"role": "assistant", "content": "ñ", "reasoning_content": "r", "tool_calls": [
            {"id": "a", "type": "function", "function": {"name": "f", "arguments": "{}"}}]}
        body = json.dumps({"choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                           "usage": {"total_tokens": 1}}, ensure_ascii=False, indent=1).encode()
        for reply in (full(body), chunked(*(b"\n" + body)[:40].partition(b"{"), (b"\n" + body)[40:])):
            answer, texts = self.ask(reply)
            self.assertEqual((texts, answer.message, answer.finish_reason, answer.usage),
                             (["ñ"], message, "stop", {"total_tokens": 1}))

    def test_an_error_of_the_callers_function_is_its_own(self):
        def broken(text):
            raise ValueError("mine")

        with self.assertRaisesRegex(ValueError, "mine"):
            self.client(self.serve(OK)).chat(BODY, broken, Cancel())


class ErrorTests(ApiTestCase):
    def test_the_servers_message_is_shown_with_the_status(self):
        for body, text in (({"error": {"message": "No such model", "code": "x"}}, "No such model"),
                           ({"error": "model not found"}, "model not found"),
                           ({"detail": "Not Found"}, '{"detail": "Not Found"}'),
                           (b"<h1>Bad\r\n  gateway\x1b</h1>", "<h1>Bad gateway</h1>")):
            self.assertEqual(self.fails(full(body, "404 Not Found")),
                             ("The server answered with error 404: %s" % text, 404))
        self.assertEqual(self.fails(full(b"", "401 Unauthorized")), ("The server answered with error 401.", 401))

    def test_a_long_error_is_cut(self):
        text, status = self.fails(full(b"x" * 5000, "400 Bad Request"))
        self.assertEqual(text, "The server answered with error 400: " + "x" * api_client.DETAIL_LENGTH + "…")

    def test_the_data_of_an_attachment_is_not_shown(self):
        data = "iVBORw0KGgo+/" * 20 + "=="
        for body, text in (
                ({"error": "Bad URL data:image/png;base64,%s." % data}, "Bad URL data:image/png;base64,…"),
                ({"error": "Bad URL 'data:application/pdf;base64,iVBOR...Ggo=', sorry"},
                 "Bad URL 'data:application/pdf;base64,…', sorry"),
                ({"error": "Not base64: %s" % data}, "Not base64: …"),
                ({"error": "No such model: %s" % ("a/b-" * 40)}, "No such model: " + "a/b-" * 40),
                (("{'input': 'data:image\\/png;base64,%s" % data.replace("/", "\\/")).encode(),
                 "{'input': 'data:image\\/png;base64,…")):
            self.assertEqual(self.fails(full(body, "400 Bad Request"))[0],
                             "The server answered with error 400: " + text)

    def test_an_error_body_is_read_only_up_to_its_limit(self):
        # The server stays silent after the limit: reading on would wait for it
        with mock.patch.object(api_client, "MAX_ERROR_BODY", 100):
            reply = hold(head("400 Bad Request", "text/plain", "Content-Length: 1000") + b"x" * 100)
            self.assertEqual(self.fails(reply)[1], 400)

    def test_an_error_in_the_middle_of_the_stream(self):
        for error in ({"message": "Overloaded " + KEY, "code": 502}, "Overloaded " + KEY):
            self.assertEqual(self.fails(chunked(delta(content="a"), event({"error": error}), DONE)),
                             ("The server reported an error: Overloaded ***", 200))
            self.assertEqual(self.texts, ["a"])
        self.assertEqual(self.fails(full({"error": {"message": "no"}})), ("The server reported an error: no", 200))

    def test_the_key_in_another_spelling_is_removed_too(self):
        def message(text):
            return json.dumps({"error": {"message": text}}).encode()

        middle = len(KEY) - 5
        spelled = {
            "NUL": KEY[:middle].encode() + b"\0" + KEY[middle:].encode(),
            "zero width": message(KEY[:middle] + "\u200b" + KEY[middle:]),
            "line break": KEY[:middle].encode() + b" \0\r\n " + KEY[middle:].encode(),
            "UTF-16": ("bad " + KEY).encode("utf-16"),
            "slash": message(json.dumps({"k": KEY}).replace("/", "\\/")),
            "u-escapes": b'{"detail": "' + "".join("\\u%04X" % ord(char) for char in KEY).encode() + b'"}',
            "upper case": message(KEY.upper()), "percent": message("".join("%%%02x" % ord(char) for char in KEY)),
        }
        for name, body in spelled.items():
            with self.subTest(name):
                text = self.fails(full(body, "401 Unauthorized", "text/plain"))[0]
                self.assertIn("***", text)
                self.assertNotRegex(text.lower(), "sk-|quo|1234|7890|003[0-9]")

    def test_the_host_of_a_redirect_does_not_show_the_key(self):
        server = self.serve(head("302 Found", "text/plain", "Location: https://sk-AbCdEf123456.example.com/"))
        text, _ = self.refused(self.client(server, "sk-AbCdEf123456").chat, BODY, print, Cancel())
        self.assertTrue(text.startswith("The server redirects to ***.example.com"), text)

    def test_the_first_part_of_a_key_at_the_end_of_a_cut_body_is_not_shown(self):
        for shown in (KEY[:-1], KEY[:12], json.dumps(KEY)[1:-6], KEY[:8].replace("", "\0")):
            with self.subTest(shown), mock.patch.object(api_client, "MAX_ERROR_BODY", 200):
                body = b" " * (196 - len(shown)) + b"bad " + shown.encode() + KEY.encode()
                self.assertEqual(self.fails(full(body, "401 Unauthorized"))[0],
                                 "The server answered with error 401: bad")
        broken = head("401 X", "text/plain", "Content-Length: 99") + b"bad " + KEY[:-1].encode()
        self.assertEqual(self.fails(broken)[0], "The server answered with error 401: bad")
        self.assertEqual(self.fails(full(b"no task", "401 X"))[0], "The server answered with error 401: no task")

    def test_the_first_part_of_a_key_with_many_spaces_is_not_shown_either(self):
        """R2-redaction-bound-comment-inaccurate: its longest spelling, also when only the last character is missing."""
        key = "a" + " " * 10 + "b" + " " * 10 + "cd"
        client = ApiClient("https://api.example.com", key)
        for spaces in ("%20", "\\" * 8 + "u0020"):
            spelled = key[:-1].replace(" ", spaces)
            self.assertEqual(client.shown("no: " + spelled, True), "no:")
            self.assertEqual(client.shown("no: " + spelled + "d!"), "no: ***!")
        self.assertEqual(client.shown("a" + "%20" * 12 + "b"), "a" + "%20" * 12 + "b", "another text")

    def test_a_line_break_beside_an_escaped_space_of_a_key_does_not_hide_it(self):
        """R3-redaction-misses-line-break-beside-escaped-space"""
        client = ApiClient("https://api.example.com", "ab cd  ef")
        longest = "\\" * 8 + "u0020"
        for space in ("%20", "+", "\\u0020", longest):
            for spelled in ("ab\n%scd%s%sef", "ab%s\r\ncd%s\n%sef", "ab%scd%s%s\nef"):
                spelled %= (space,) * 3
                self.assertEqual(client.shown("no: %s!" % spelled), "no: ***!")
                self.assertEqual(client.shown("no: " + spelled[:-1], True), "no:")
        every = "".join("\\" * 8 + "u%04x" % ord(char) for char in "ab")
        client = ApiClient("https://api.example.com", "ab bbbbbbbbbbx")  # the longest start there can be
        self.assertEqual(client.shown("no: " + every + "\n" + longest + every[13:] * 10, True), "no:")

    def test_an_answer_that_ends_early(self):
        partial = delta(content="a")
        for reply in (head() + partial, head() + partial + b'data: {"choi', chunked(partial), head(), b"",
                      head("200 OK", "text/event-stream", "Transfer-Encoding: chunked") + chunks(partial),
                      head("200 OK", "application/json", "Content-Length: 99") + b'{"choices": ['):
            self.assertEqual(self.fails(reply)[0], CUT, reply)

    def test_an_answer_that_is_no_chat_answer(self):
        for reply in (full(b"<html>Welcome</html>", "200 OK", "text/html"), chunked(b"data: {nope\n\n"),
                      chunked(b"data: []\n\n"), chunked(DONE), full({"object": "list"}), full(b"{nope"),
                      chunked(b"data: " + b"[" * 200000 + b"\n\n"), b"SSH-2.0-OpenSSH_9\r\n"):
            self.assertEqual(self.fails(reply)[0], INVALID, reply[:200])

    def early(self, answer, leave):
        """The error of a request whose body the server does not read: it sends ``answer`` and then closes the
        connection (``leave``) or keeps it."""
        def reply(server, connection):
            while b"\r\n\r\n" not in connection.recv(65536, socket.MSG_PEEK):
                pass
            connection.sendall(answer)
            if not leave:
                server.reached.wait(PATIENCE)

        server = self.serve(reply)
        body = dict(BODY, messages=[{"role": "user", "content": "x" * 30_000_000}])  # more than the sockets' buffers
        try:
            return self.refused(self.client(server).chat, body, print, RecordingCancel())
        finally:
            server.reached.set()

    def test_a_refusal_sent_before_the_whole_request_is_read(self):
        refusal = full({"error": "too big"}, "413 Content Too Large")
        self.assertEqual(self.early(b"", True), (CUT, None))
        with mock.patch.object(api_client, "READ_TIMEOUT", 0.3), mock.patch.object(api_client, "CONNECT_TIMEOUT", 0.3):
            self.assertEqual(self.early(refusal, False), ("The server answered with error 413: too big", 413))
            self.assertEqual(self.early(b"", False), ("The server sent nothing for 0 seconds.", None))

    @unittest.skipIf(sys.platform == "win32", "Windows drops what arrived before a reset: the user sees CUT instead "
                                              "(docs/operations/errors.md)")
    def test_a_refusal_of_a_server_that_leaves_at_once(self):
        """It closes with the rest of the request unread, which resets the connection: the answer is already here."""
        refusal = full({"error": "too big"}, "413 Content Too Large")
        self.assertEqual(self.early(refusal, True), ("The server answered with error 413: too big", 413))

    def test_a_silent_server_times_out(self):
        with mock.patch.object(api_client, "READ_TIMEOUT", 0.1):
            for data in (b"", head() + delta(content="a")):
                self.assertEqual(self.fails(hold(data))[0], "The server sent nothing for 0 seconds.")
        self.assertEqual((api_client.CONNECT_TIMEOUT, api_client.READ_TIMEOUT), (15, 300))

    def test_a_connection_that_times_out(self):
        server = self.serve()
        with mock.patch.object(socket, "create_connection", side_effect=TimeoutError("timed out")) as dial:
            text, status = self.refused(self.client(server).chat, BODY, print, Cancel())
        self.assertEqual((text, status), ("127.0.0.1 did not answer in 15 seconds.", None))
        self.assertEqual(dial.call_args.args[1], 15)

    def test_an_unexpected_error_while_connecting_does_not_leave_the_caller_waiting(self):
        caught = []

        def ask():
            try:
                ApiClient("https://api.example.com", KEY).chat(BODY, print, Cancel())
            except Exception as exc:
                caught.append(exc)

        with mock.patch.object(socket, "create_connection", side_effect=RuntimeError("boom")):
            thread = threading.Thread(target=ask, daemon=True)
            thread.start()
            thread.join(PATIENCE / 4)
        self.assertEqual([(type(e), str(e)) for e in caught],
                         [(ApiError, "Could not connect to api.example.com (RuntimeError: boom).")])

    def test_a_name_that_is_not_found(self):
        with mock.patch.object(socket, "create_connection", side_effect=socket.gaierror(-2, "Name not known")):
            text, status = self.refused(ApiClient("https://api.example.com", KEY).chat, BODY, print, Cancel())
        self.assertEqual((text, status), ("Could not connect to api.example.com (Name not known).", None))

    def test_the_key_is_removed_from_every_error(self):
        inside = json.dumps({"error": {"message": "bad key " + KEY}}).encode()
        raw = json.dumps({"detail": "bad key " + KEY}).encode()  # shown as it came: the key in its JSON form
        moved = "Location: https://%s.example.com/" % "sk-1234567890"
        for reply in (full(inside, "401 Unauthorized"), full(raw, "401 Unauthorized"),
                      full(b"x" * (api_client.DETAIL_LENGTH - 8) + KEY.encode(), "403 Forbidden"),  # at the cut
                      full(inside, "429 Too Many Requests"), chunked(event({"error": KEY})), chunked(KEY.encode()),
                      KEY.encode() + b"\r\n\r\n", b"HTTP/1.1 " + KEY.encode() + b"\r\n\r\n"):
            self.fails(*[reply] * 3)  # refused() looks for it
        client = ApiClient("http://127.0.0.1:%d" % self.serve(full(b"", "302 Found", "text/plain", moved)).port,
                           "sk-1234567890")
        self.assertEqual(self.refused(client.chat, BODY, print, Cancel())[0],
                         "The server redirects to ***.example.com, which MaxFCAgent does not follow. Correct the "
                         "provider's address.")


class LimitTests(ApiTestCase):
    def test_a_long_line_is_refused(self):
        with mock.patch.object(api_client, "MAX_EVENT", 2000):
            line = b"data: " + b"x" * 3000
            for reply in (hold(head() + line), chunked(*[b"data: " + b"x" * 900 + b"\n"] * 3 + [b"\n"]),
                          hold(head("200 OK", "application/json") + b"{" + line)):
                self.assertEqual(self.fails(reply)[0], TOO_LARGE)

    def test_a_long_answer_is_refused(self):
        with mock.patch.object(api_client, "MAX_ANSWER", 2000):
            self.assertEqual(self.fails(hold(head() + b": keep-alive\n\n" * 1000))[0], TOO_LARGE)
            self.assertEqual(self.ask(OK)[1], ["ok"])

    def test_too_many_tool_calls_are_refused(self):
        with mock.patch.object(api_client, "MAX_TOOL_CALLS", 2):
            self.assertEqual(self.fails(chunked(*(tool(index=i, id=str(i)) for i in range(3))))[0], TOO_LARGE)

    def test_a_long_model_list_is_refused(self):
        with mock.patch.object(api_client, "MAX_MODELS_BODY", 100):
            client = self.client(self.serve(full({"data": [{"id": "x" * 200}]})))
            self.assertEqual(self.refused(client.models, Cancel())[0], TOO_LARGE)


class ModelsTests(ApiTestCase):
    def test_the_ids_of_the_list(self):
        server = self.serve(chunked(b'{"data": [{"id": "a"}, {"id": "\xc3', b'\xb1"}, {"id": 3}, {}, 7]}',
                                    kind="application/json"))
        self.assertEqual(self.client(server).models(Cancel()), ["a", "ñ"])
        self.assertTrue(server.requests[0].startswith(b"GET /v1/models HTTP/1.1\r\n"))
        self.assertIn(b"Authorization: Bearer " + KEY.encode(), server.requests[0])

    def test_another_address_of_the_same_server(self):
        server = self.serve(full({"data": []}))
        self.assertEqual(self.client(server).models(Cancel(), "http://127.0.0.1:%d/go/models" % server.port), [])
        self.assertTrue(server.requests[0].startswith(b"GET /go/models "))

    def test_an_address_of_another_server_never_gets_the_key(self):
        server, other = self.serve(), self.serve()
        for url in ("http://127.0.0.1:%d/models" % other.port, "http://localhost:%d/models" % server.port,
                    "https://127.0.0.1:%d/models" % server.port):
            self.assertEqual(self.refused(self.client(server).models, Cancel(), url)[0],
                             "The address of the model list must be on the provider's own server.")
        self.assertEqual(self.dialled, [])

    def test_an_answer_without_a_list(self):
        for body in ({"models": []}, [], b"<html>"):
            self.assertEqual(self.refused(self.client(self.serve(full(body))).models, Cancel()), (INVALID, 200))

    def test_its_errors(self):
        client = self.client(self.serve(full({"error": KEY}, "401 Unauthorized"),
                                        head("200 OK", "text/plain", "Content-Length: 9") + b"{"))
        self.assertEqual(self.refused(client.models, Cancel()), ("The server answered with error 401: ***", 401))
        self.assertEqual(self.refused(client.models, Cancel())[0], CUT)

    def test_a_cancelled_list_is_none(self):
        cancel = Cancel()
        cancel.cancel()
        self.assertIsNone(self.client(self.serve()).models(cancel))
        self.assertEqual(self.dialled, [])


class CancelTests(ApiTestCase):
    def cancelled(self, client, reached, cancel=None):
        """Cancel the request once ``reached`` is set; the answer, which must come promptly."""
        cancel, result = cancel or Cancel(), []
        thread = threading.Thread(target=lambda: result.append(client.chat(BODY, lambda text: None, cancel)),
                                  daemon=True)
        thread.start()
        self.assertTrue(reached.wait(PATIENCE))
        start = time.monotonic()
        cancel.cancel()
        thread.join(PATIENCE)
        self.assertLess(time.monotonic() - start, PROMPT)
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0].cancelled)
        return result[0]

    def test_while_connecting(self):
        reached, release, late = threading.Event(), threading.Event(), mock.Mock()

        def dial(address, timeout):
            reached.set()
            release.wait(PATIENCE)
            return late

        with mock.patch.object(socket, "create_connection", dial):
            answer = self.cancelled(ApiClient("https://api.example.com", KEY), reached)
        self.assertEqual(answer.message, {"role": "assistant", "content": ""})
        late.close.assert_not_called()
        release.set()
        limit = time.monotonic() + PATIENCE
        while not late.close.called and time.monotonic() < limit:
            time.sleep(0.005)
        late.close.assert_called_once_with()  # the connection that came too late is not left open

    def test_just_after_connecting(self):
        cancel, server, dup = Cancel(), self.serve(hold(b"")), socket.socket.dup

        def dup_and_cancel(sock):
            cancel.cancel()
            return dup(sock)

        start = time.monotonic()
        with mock.patch.object(socket.socket, "dup", dup_and_cancel):
            self.assertTrue(self.client(server).chat(BODY, print, cancel).cancelled)
        self.assertLess(time.monotonic() - start, PROMPT)

    def test_in_the_tls_handshake(self):
        def reply(server, connection):
            connection.recv(1)
            server.reached.set()
            while connection.recv(65536):
                pass

        server = self.serve(reply)
        self.cancelled(ApiClient("https://127.0.0.1:%d" % server.port, KEY), server.reached)

    def test_while_the_request_is_sent(self):
        body = dict(BODY, messages=[{"role": "user", "content": "x" * 30_000_000}])
        # Also when the cancel ends the send but not a read after it, as Windows does now and then
        for shut in (socket.SHUT_RDWR, socket.SHUT_WR):
            left = threading.Event()

            def reply(server, connection, left=left):
                connection.recv(65536)
                server.reached.set()
                left.wait(PATIENCE)  # it reads no more, so that the rest of the request waits in the client

            server = self.serve(reply)
            self.addCleanup(left.set)
            with self.subTest(shut=shut), mock.patch.dict(BODY, body), mock.patch.object(socket, "SHUT_RDWR", shut):
                self.cancelled(self.client(server), server.reached)

    def test_while_waiting_for_the_headers(self):
        server = self.serve(hold(b""))
        self.cancelled(self.client(server), server.reached)

    def test_in_the_middle_of_the_stream(self):
        got = threading.Event()
        server = self.serve(hold(head() + delta(content="par") + tool(index=0, id="a", function={"name": "f"})))
        client, chat = self.client(server), ApiClient.chat
        with mock.patch.object(ApiClient, "chat",
                               lambda self, body, on_text, cancel: chat(self, body, lambda text: got.set(), cancel)):
            answer = self.cancelled(client, got)
        # The text the user saw is kept; a call that may be half received is not
        self.assertEqual(answer.message, {"role": "assistant", "content": "par"})
        self.assertIsNone(answer.finish_reason)

    def test_in_an_error_body(self):
        server = self.serve(hold(head("400 Bad Request", "text/plain", "Content-Length: 9") + b"x"))
        self.cancelled(self.client(server), server.reached)

    def test_in_the_wait_before_another_try(self):
        reached = threading.Event()

        class Waiting(Cancel):
            def wait(self, seconds):
                reached.set()
                return super().wait(seconds)

        server = self.serve(full(b"", "503 Unavailable", "text/plain", "Retry-After: 20"), OK)
        self.cancelled(self.client(server), reached, Waiting())
        self.assertEqual(len(server.requests), 1)

    def test_before_the_request_nothing_is_sent(self):
        cancel = Cancel()
        cancel.cancel()
        server = self.serve(OK)
        self.assertTrue(self.client(server).chat(BODY, print, cancel).cancelled)
        self.assertEqual(self.dialled, [])

    def test_from_the_callers_function_no_more_text_comes(self):
        cancel, texts = Cancel(), []

        def on_text(text):
            texts.append(text)
            cancel.cancel()

        answer = self.client(self.serve(chunked(delta(content="a") + delta(content="b") + delta("stop") + DONE))).chat(
            BODY, on_text, cancel)
        self.assertEqual((texts, answer.cancelled, answer.message["content"]), (["a"], True, "a"))


class AddressTests(ApiTestCase):
    def test_plain_http_only_for_this_computer(self):
        for url in ("http://api.example.com/v1", "http://127.0.0.1.example.com", "http://192.168.0.2:8000/v1"):
            self.assertEqual(self.refused(ApiClient, url, KEY)[0],
                             "The provider's address must start with https://; http:// is only for a server on this "
                             "computer (localhost).")
        for url in ("http://localhost:1/v1", "http://127.0.0.1/v1", "http://[::1]:1/v1", "https://api.example.com"):
            ApiClient(url, KEY)

    def test_an_address_with_more_than_a_server_and_a_path_is_refused(self):
        for url in ("https://user:pw@api.example.com/v1", "https://user@api.example.com",
                    "https://api.example.com/v1?key=" + KEY, "https://api.example.com/v1#x",
                    "https://api.example.com/a b", "https://api.example.com/ñ"):
            self.assertEqual(self.refused(ApiClient, url, KEY)[0],
                             "The provider's address can have only a server name, a port and a path, without spaces or "
                             "accents.", url)

    def test_an_address_without_a_server_is_refused_as_the_key_store_does(self):
        for url in ("api.example.com", "https://good.example\\@evil.example"):
            self.assertEqual(self.refused(ApiClient, url, KEY)[0],
                             "The provider's address must be http:// or https:// followed by a server name.", url)

    def test_a_redirect_is_not_followed(self):
        target = self.serve(OK)
        for status in ("301 Moved", "307 Temporary Redirect", "308 Permanent Redirect"):
            reply = full(b"", status, "text/plain", "Location: http://user@localhost:%d/x" % target.port)
            self.assertEqual(self.fails(reply), ("The server redirects to localhost, which MaxFCAgent does not follow. "
                                                 "Correct the provider's address.", int(status[:3])))
        self.assertEqual(self.fails(full(b"", "302 Found", "text/plain", "Location: http://[x"))[1], 302)
        self.assertEqual(target.requests, [])


class TlsTests(ApiTestCase):
    def test_the_default_context_with_the_providers_name(self):
        server, context = self.serve(OK), PlainContext()
        self.route[("api.example.com", 443)] = ("127.0.0.1", server.port)
        with mock.patch.object(ssl, "create_default_context", return_value=context) as made:
            self.assertEqual(ApiClient("https://API.example.com/v1", KEY).chat(BODY, lambda text: None, Cancel())
                             .message["content"], "ok")
        made.assert_called_once_with()
        self.assertEqual(context.names, ["api.example.com"])
        self.assertIn(b"\r\nHost: api.example.com\r\n", server.requests[0])

    def test_a_certificate_that_is_refused(self):
        error = ssl.SSLCertVerificationError(1, "certificate verify failed: %s" % KEY)
        error.verify_message = "self-signed certificate"
        server = self.serve(OK)
        with mock.patch.object(ssl, "create_default_context", return_value=PlainContext(error)):
            text, status = self.refused(ApiClient("https://127.0.0.1:%d" % server.port, KEY).chat, BODY, print,
                                        Cancel())
        self.assertEqual((text, status), ("No secure connection to 127.0.0.1 (self-signed certificate).", None))

    def test_a_server_without_tls_never_gets_the_key(self):
        received = []

        def reply(server, connection):
            received.append(connection.recv(65536))
            connection.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
            received.append(connection.recv(65536))

        server = self.serve(reply)
        text, _ = self.refused(ApiClient("https://127.0.0.1:%d" % server.port, KEY).chat, BODY, print, Cancel())
        self.assertRegex(text, r"^No secure connection to 127\.0\.0\.1 \(.+\)\.$")
        server.close()
        self.assertNotIn(KEY.encode(), b"".join(received))


class ProxyTests(ApiTestCase):
    URL = "https://api.example.com/v1"

    def through(self, proxy, reply, context=None):
        """A request with ``https_proxy`` set to ``proxy``, answered by ``reply``."""
        server = self.serve(reply)
        self.route[("proxy.example.com", 3128)] = ("127.0.0.1", server.port)
        self.server = server
        with mock.patch.dict(os.environ, {"https_proxy": proxy, "no_proxy": "direct.example.com"}), \
                mock.patch.object(ssl, "create_default_context", return_value=context or PlainContext()):
            return ApiClient(self.URL, KEY).chat(BODY, lambda text: None, Cancel())

    def tunnel(self, server, connection):
        server.requests.append(server.request(connection))
        connection.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        server.requests.append(server.request(connection))
        connection.sendall(OK)

    def test_the_request_goes_through_a_tunnel_and_the_proxy_never_gets_the_key(self):
        context = PlainContext()
        for proxy in ("http://user:p%40ss@proxy.example.com:3128", "proxy.example.com:3128"):
            self.assertEqual(self.through(proxy, self.tunnel, context).message["content"], "ok")
            connect, request = self.server.requests
            self.assertTrue(connect.startswith(b"CONNECT api.example.com:443 HTTP/1."))
            self.assertNotIn(KEY.encode(), connect)
            self.assertEqual(b"Proxy-Authorization: Basic dXNlcjpwQHNz\r\n" in connect, "@" in proxy)
            self.assertIn(b"Authorization: Bearer " + KEY.encode(), request)  # inside the tunnel's TLS
            self.assertNotIn(b"Proxy-Authorization", request)
        self.assertEqual(context.names, ["api.example.com"] * 2)
        self.assertEqual({address for address, _ in self.dialled}, {("proxy.example.com", 3128)})

    def test_a_proxy_that_answers_itself_never_gets_the_key(self):
        received = []

        def reply(server, connection):
            received.append(server.request(connection))
            connection.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            received.append(connection.recv(65536))
            connection.sendall(OK)
            received.append(connection.recv(65536))

        with self.assertRaises(ApiError):
            self.through("http://proxy.example.com:3128", reply, ssl.create_default_context())
        self.server.close()
        self.assertGreater(len(received[1]), 0)
        self.assertNotIn(KEY.encode(), b"".join(received))

    def test_a_proxy_that_refuses(self):
        proxy = "http://user:s3cret@proxy.example.com:3128"
        reply = b"HTTP/1.1 407 Who are you s3cret\r\n\r\n"
        text, status = self.refused(self.through, proxy, reply)
        self.assertEqual((text, status), ("Could not connect to api.example.com (proxy proxy.example.com:3128) "
                                          "(Tunnel connection failed: 407 Who are you ***).", None))

    def test_the_encoded_password_of_a_proxy_is_not_shown(self):
        reply = b"HTTP/1.1 407 No: Basic dXNlcjpwQHNz\r\n\r\n"
        text, _ = self.refused(self.through, "http://user:p%40ss@proxy.example.com:3128", reply)
        self.assertIn("407 No: Basic ***)", text)

    def test_a_proxy_password_with_spaces_or_accents_is_not_shown(self):
        """R3-redaction-loses-quoted-proxy-password-forms"""
        # Audited: an invented password, the test checks that it is not shown (added nosec B105)
        password = "mi clave ñandú 9😀z"  # nosec B105
        quoted = urllib.parse.quote(password)
        for shown in (quoted, quoted.lower(), urllib.parse.quote_plus(password), json.dumps(password)[1:-1],
                      password.encode().decode("latin-1"), json.dumps(json.dumps(password))):
            with self.subTest(shown):
                text, _ = self.refused(self.through, "http://user:%s@proxy.example.com:3128" % quoted,
                                       b"HTTP/1.1 407 No: " + shown.encode("latin-1") + b" end\r\n\r\n")
                self.assertRegex(text, r"407 No: \W*\*\*\*\W* end\)")

    def test_a_proxy_of_another_kind_is_refused(self):
        for proxy in ("socks5://proxy.example.com:3128", "http://", "http://proxy.example.com:port"):
            text, _ = self.refused(self.through, proxy, b"")
            self.assertEqual(text, "MaxFCAgent cannot use the system's proxy: it must be an http:// one.")
        self.assertEqual(self.dialled, [])

    def test_a_password_is_not_sent_in_clear_to_an_https_proxy(self):
        text, _ = self.refused(self.through, "https://user:s3cret@proxy.example.com:3128", self.tunnel)
        self.assertEqual(text, "MaxFCAgent cannot use the system's https:// proxy: its user and password would be sent "
                               "without encryption.")
        self.assertEqual(self.dialled, [])
        self.assertEqual(self.through("https://proxy.example.com:3128", self.tunnel).message["content"], "ok")

    def test_no_proxy_for_an_excluded_or_a_loopback_address(self):
        environ = {"https_proxy": "http://proxy.example.com:3128", "http_proxy": "http://proxy.example.com:3128",
                   "no_proxy": "direct.example.com"}
        server = self.serve(OK, OK, OK)
        self.route[("direct.example.com", 443)] = ("127.0.0.1", server.port)
        with mock.patch.dict(os.environ, environ), \
                mock.patch.object(ssl, "create_default_context", return_value=PlainContext()):
            for url in ("https://direct.example.com", "https://127.0.0.1:%d" % server.port,
                        "http://127.0.0.1:%d" % server.port):
                ApiClient(url, KEY).chat(BODY, lambda text: None, Cancel())
        self.assertNotIn("proxy.example.com", [address[0] for address, _ in self.dialled])
        self.assertEqual(len(server.requests), 3)


class RetryTests(ApiTestCase):
    def tries(self, *replies):
        """(the answer or the error's text, the waits, the requests made)."""
        cancel, server = RecordingCancel(), self.serve(*replies)
        try:
            result = self.client(server).chat(BODY, lambda text: None, cancel).message["content"]
        except ApiError as exc:
            result = exc.status
        return result, cancel.waits, len(server.requests)

    def test_a_busy_server_is_asked_again(self):
        for status in ("429 Too Many", "500 Error", "502 Bad Gateway", "503 Unavailable"):
            busy = full({"error": "busy"}, status)
            self.assertEqual(self.tries(busy, OK), ("ok", [1], 2))
            self.assertEqual(self.tries(busy, busy, busy, OK), (int(status[:3]), [1, 3], 3))

    def test_no_other_answer_is_asked_for_again(self):
        for status in ("400 Bad", "401 No", "404 No", "501 No", "504 Timeout", "529 Overloaded"):
            self.assertEqual(self.tries(full(b"", status), OK), (int(status[:3]), [], 1))
        for reply, status in ((b"", None), (head() + delta(content="a"), 200), (chunked(event({"error": "x"})), 200)):
            self.assertEqual(self.tries(reply, OK), (status, [], 1))

    def test_the_wait_the_server_asks_for(self):
        def busy(value):
            return full(b"", "429 Too Many", "text/plain", "Retry-After: " + value)

        self.assertEqual(self.tries(busy("7"), OK), ("ok", [7], 2))
        self.assertEqual(self.tries(busy("30"), OK), ("ok", [30], 2))
        self.assertEqual(self.tries(busy("31"), OK), (429, [], 1))  # too long: the user hears of it now
        self.assertEqual(self.tries(busy("9" * 5000), OK), (429, [], 1))
        for odd in ("soon", "-5", "1e9", "\xb2"):
            self.assertEqual(self.tries(busy(odd), OK), ("ok", [1], 2), odd)
        self.assertEqual(self.tries(busy("Wed, 21 Oct 2015 07:28:00 GMT"), OK), ("ok", [0], 2))
        result, (wait,), _ = self.tries(busy(email.utils.formatdate(time.time() + 20, usegmt=True)), OK)
        self.assertTrue(result == "ok" and 5 < wait <= 20, wait)

    def test_a_refused_connection_is_tried_again(self):
        server = self.serve(OK)
        for refusals, waits in ((1, [1]), (3, [1, 3])):
            cancel, left = RecordingCancel(), [ConnectionRefusedError(111, "Connection refused")] * refusals

            def dial(address, timeout, source_address=None):
                if left:
                    raise left.pop()
                return create_connection(address, timeout)

            with mock.patch.object(socket, "create_connection", dial):
                if refusals == 1:
                    self.assertEqual(self.client(server).chat(BODY, lambda text: None, cancel).message["content"], "ok")
                else:
                    self.assertEqual(self.refused(self.client(server).chat, BODY, print, cancel)[0],
                                     "Could not connect to 127.0.0.1 (Connection refused).")
            self.assertEqual(cancel.waits, waits)

    def test_the_model_list_is_asked_for_again_too(self):
        client = self.client(self.serve(full(b"", "503 Unavailable"), full({"data": [{"id": "a"}]})))
        self.assertEqual(client.models(RecordingCancel()), ["a"])


if __name__ == "__main__":
    unittest.main()
