"""A question sent while the engine behind our gateway is being changed.

Measured on the live gateway, 2026-12-24: 502 for 10 to 30 seconds, then answers
again. The Hub had seen the model "up" shortly before, so the question itself
meets the gap.
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest

from apps.infra.llm_app.assistant import transport
from apps.infra.llm_app.assistant.destinations import _entry
from apps.infra.llm_app.assistant.provider_errors import TransportError

QUESTION = [{"role": "user", "content": "1+1?"}]
WHOLE = {"choices": [{"message": {"content": "2"}, "finish_reason": "stop"}]}
PIECE = {"choices": [{"delta": {"content": "2"}, "finish_reason": None}]}


class _Gateway:
    """Refuses the first ``refusals`` questions with ``status``, then answers.

    The next ``breaks`` streamed answers end in the middle.
    """

    def __init__(self, refusals=0, status=502, breaks=0):
        self.refusals, self.status, self.asked = refusals, status, 0
        self.breaks = breaks

    def __enter__(self):
        gateway = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                gateway.asked += 1
                refused = gateway.asked <= gateway.refusals
                self.send_response(gateway.status if refused else 200)
                self.end_headers()
                if refused:
                    self.wfile.write(b'{"error": {"message": "no engine"}}')
                elif body.get("stream"):
                    self.wfile.write(f"data: {json.dumps(PIECE)}\n\n".encode())
                    if gateway.asked > gateway.refusals + gateway.breaks:
                        self.wfile.write(b"data: [DONE]\n\n")
                else:
                    self.wfile.write(json.dumps(WHOLE).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/v1"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def _entry_of(gateway, seconds, **more):
    return _entry(
        {"provider": "P", "model": "m", "api_base": gateway.base}
        | {"wait_through_gap_seconds": seconds, **more}
    )


def _whole(entry):
    try:
        return transport.complete(entry, QUESTION)["content"]
    except TransportError as exc:
        return exc.category


def _streamed(entry):
    events = list(transport.stream(entry, QUESTION))
    text = "".join(e["text"] for e in events if e["type"] == "chunk")
    return text or next(e["category"] for e in events if e["type"] == "error")


@pytest.fixture(params=[_whole, _streamed], ids=["whole", "streamed"])
def ask(request):
    return request.param


def test_a_gap_that_closes_in_time_is_waited_out(ask):
    # Arrange
    with _Gateway(refusals=2) as gateway:
        # Act
        answer = ask(_entry_of(gateway, 40))
    # Assert
    assert (answer, gateway.asked) == ("2", 3)


def test_a_gap_longer_than_the_wait_ends_with_the_error(ask):
    # Arrange
    with _Gateway(refusals=99) as gateway:
        # Act
        answer = ask(_entry_of(gateway, 2))
    # Assert
    assert (answer, gateway.asked) == ("unavailable", 3)


def test_an_ai_without_the_setting_is_asked_once(ask):
    # Arrange
    with _Gateway(refusals=99) as gateway:
        # Act
        answer = ask(_entry_of(gateway, 0))
    # Assert
    assert (answer, gateway.asked) == ("unavailable", 1)


def test_an_error_of_the_engine_itself_is_not_repeated(ask):
    # Arrange
    with _Gateway(refusals=99, status=500) as gateway:
        # Act
        answer = ask(_entry_of(gateway, 40))
    # Assert
    assert (answer, gateway.asked) == ("unavailable", 1)


def test_stopping_ends_the_wait():
    # Arrange
    stop = Event()
    with _Gateway(refusals=99) as gateway:
        # Act
        events = []
        for event in transport.stream(_entry_of(gateway, 40), QUESTION, stop=stop):
            events.append(event["type"])
            stop.set()
    # Assert
    assert (events, gateway.asked) == (["waiting"], 1)


@pytest.mark.parametrize(
    "breaks, seconds, told",
    [
        (1, 40, ("2", 2)),  # asked again, and only the whole answer is there
        (2, 40, ("unavailable", 2)),  # not a third time
        (1, 0, ("unavailable", 1)),  # an AI without the setting
    ],
)
def test_an_answer_cut_by_the_change_is_asked_for_once_more(breaks, seconds, told):
    # Arrange
    with _Gateway(breaks=breaks) as gateway:
        # Act
        answer = _whole(_entry_of(gateway, seconds, self_hosted=True))
    # Assert
    assert (answer, gateway.asked) == told
