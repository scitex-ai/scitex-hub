"""A finished answer's connection is closed after its end, not in the middle of it."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest

from apps.infra.llm_app.assistant import transport
from apps.infra.llm_app.assistant.destinations import _entry

QUESTION = [{"role": "user", "content": "1+1?"}]
PIECE = {"choices": [{"delta": {"content": "2"}, "finish_reason": "stop"}]}


class _Server:
    """Streams one answer; its end comes ``pause`` seconds after ``[DONE]``."""

    def __init__(self, pause):
        self.pause, self.ended, self.over = pause, None, Event()
        self.sessions = []

    def __enter__(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _chunk(self, data):
                self.wfile.write(f"{len(data):x}\r\n".encode() + data + b"\r\n")
                self.wfile.flush()

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                server.sessions.append(self.headers.get("X-Session-Id"))
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self._chunk(f"data: {json.dumps(PIECE)}\n\n".encode())
                self._chunk(b"data: [DONE]\n\n")
                try:
                    # A closed connection shows itself at the second write.
                    for _ in range(4):
                        time.sleep(server.pause / 4)
                        self._chunk(b": still ending\n\n")
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                    server.ended = "whole"
                except OSError:
                    server.ended = "broken"
                server.over.set()

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        Thread(target=self.http.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.http.server_port}/v1"
        return self

    def __exit__(self, *exc):
        self.http.shutdown()
        self.http.server_close()


def _entry_of(server, **more):
    return _entry({"provider": "P", "model": "m", "api_base": server.base, **more})


def _round(entry):
    return transport.complete(entry, QUESTION)["content"]


def _streamed(entry):
    events = transport.stream(entry, QUESTION)
    return "".join(e["text"] for e in events if e["type"] == "chunk")


@pytest.mark.parametrize("ask", [_round, _streamed], ids=["round", "streamed"])
def test_the_server_can_end_its_answer(ask):
    # Arrange
    with _Server(pause=0.4) as server:
        # Act
        answer = ask(_entry_of(server, self_hosted=True))
        server.over.wait(5)
    # Assert
    assert (answer, server.ended) == ("2", "whole")


@pytest.mark.parametrize("ask", [_round, _streamed], ids=["round", "streamed"])
def test_a_server_that_does_not_end_holds_nobody_up(ask):
    # Arrange
    with _Server(pause=40) as server:
        entry, started = _entry_of(server, self_hosted=True), time.monotonic()
        # Act
        answer = ask(entry)
    # Assert
    assert (answer, time.monotonic() - started < 5) == ("2", True)


def test_each_request_to_our_own_model_has_a_session_of_its_own():
    # Arrange
    with _Server(pause=0) as server:
        entry = _entry_of(server, self_hosted=True)
        # Act
        for _ in range(2):
            _round(entry)
    # Assert
    assert None not in server.sessions and len(set(server.sessions)) == 2


def test_somebody_elses_server_is_told_no_session():
    # Arrange
    with _Server(pause=0) as server:
        # Act
        _streamed(_entry_of(server))
    # Assert
    assert server.sessions == [None]
