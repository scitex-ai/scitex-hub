"""A provider that behaves like the free model a new person gets: a real server.

``SmallModel`` speaks the chat-completions protocol. It has a limit of tokens a
minute for request and reply together (Groq's free plan: 8,000) and answers 413
or 429 like Groq when a request does not fit; the minute never ends, so a test
sees what the whole conversation needs. ``mood`` is how it answers:

* ``"calls"``: it calls the first tool it is offered, without arguments;
* ``"plain"``: a harmless sentence;
* ``"words"``: it says it did the work and calls nothing;
* ``"empty"``: an empty answer; ``"cut"``: only thinking, stopped at the limit;
* ``"down"``: 429 with an hour to wait;
* ``"busy"``: 429 with one second to wait, once, then as ``"plain"``;
* ``"toolish"``: it calls a tool nobody offered, which the provider refuses
  (Groq's ``tool_use_failed``), once, then as ``"plain"``.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

LIMIT = 8_000
#: What the free model wrote on 2026-12-24, more or less.
CLAIM = "確認しました。平均は 589.1 で、完了しました。"


def tokens(value) -> int:
    """At least what a tokenizer counts: a token for every three bytes."""
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8")) // 3


class SmallModel:
    def __init__(self, mood: str = "calls"):
        self.mood, self.used = mood, 0
        #: The request bodies, in order, and what each cost.
        self.requests, self.costs = [], []

    def answer(self, body: dict) -> tuple[int, dict]:
        cost = tokens(body["messages"]) + tokens(body.get("tools") or [])
        asked = cost + body["max_tokens"]
        self.requests.append(body)
        self.costs.append(cost)
        first = len(self.requests) == 1
        if self.mood == "busy" and first:
            message = "Rate limit reached. Please try again in 1s."
            error = {"message": message, "code": "rate_limit_exceeded"}
            return 429, {"error": error}
        if self.mood == "toolish" and first:
            message = "Tool choice is none, but model called a tool"
            return 400, {"error": {"message": message, "code": "tool_use_failed"}}
        if self.mood == "down" or self.used + asked > LIMIT:
            message = (
                f"Rate limit reached: Limit {LIMIT}, Used {self.used}, Requested "
                f"{asked}. Please try again in 60m0s."
            )
            error = {"message": message, "code": "rate_limit_exceeded"}
            return (413 if asked > LIMIT else 429), {"error": error}
        self.used += cost + 100
        message, finish = {"role": "assistant", "content": ""}, "stop"
        if self.mood == "words":
            message["content"] = CLAIM
        elif self.mood in ("plain", "busy", "toolish"):
            message["content"] = "まず、平均とばらつきの本から始めるといいです。"
        elif self.mood == "cut":
            finish = "length"
        elif self.mood == "calls" and body.get("tools"):
            name = body["tools"][0]["function"]["name"]
            call = {"name": name, "arguments": "{}"}
            message["tool_calls"] = [{"id": "c1", "type": "function", "function": call}]
        elif self.mood == "calls":
            message["content"] = "はい。"
        usage = {
            "prompt_tokens": cost,
            "completion_tokens": 100,
            "total_tokens": cost + 100,
        }
        return 200, {
            "id": "c",
            "object": "chat.completion",
            "created": 1,
            "model": body["model"],
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": usage,
        }

    def __enter__(self):
        model = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, status: int, body: dict):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def do_GET(self):
                self._send(200, {"data": []})

            def do_POST(self):
                size = int(self.headers["Content-Length"])
                body = json.loads(self.rfile.read(size))
                status, answer = model.answer(body)
                if status == 200 and body.get("stream"):
                    self._stream(answer["choices"][0])
                else:
                    self._send(status, answer)

            def _stream(self, choice: dict):
                said = {"content": choice["message"].get("content") or ""}
                events = [
                    {"choices": [{"delta": said}]},
                    {"choices": [{"delta": {}, "finish_reason": choice["finish_reason"]}]},
                ]
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for event in events:
                    self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}/v1"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.thread.join()


# EOF
