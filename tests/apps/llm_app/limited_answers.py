"""An AI provider that ends its answers where the test says: a real HTTP server.

``LimitedProvider`` speaks the OpenAI chat-completions protocol (vLLM, Groq,
OpenAI) and, under ``/v1/messages``, Anthropic's; whole and streamed. A reply is
a dict: ``content``, ``reasoning`` (thinking the server keeps apart, as vLLM's
reasoning parser does), ``tool_calls``, ``finish`` (the OpenAI word; Anthropic's
is derived from it) or ``error`` (status, message). ``usage`` is
``(prompt, completion)``; without it a cut-off answer has used all its limit.
``stall`` keeps the server silent that many seconds before the end (of a stream) or
before the answer.
"""

from __future__ import annotations

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

#: What Anthropic calls each OpenAI finish reason.
STOP_REASONS = {"length": "max_tokens", "stop": "end_turn", "tool_calls": "tool_use"}


def cut_call(name: str, arguments: str, call_id: str = "c1") -> dict:
    """A tool call as the model had written it when it was stopped."""
    function = {"name": name, "arguments": arguments}
    return {"id": call_id, "type": "function", "function": function}


class LimitedProvider:
    def __init__(self, replies):
        self.replies = list(replies)
        #: The request bodies, in order.
        self.requests = []
        #: Answers whose reader went away before their end.
        self.hung_up = 0

    def __enter__(self):
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"data": []}')

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                provider.requests.append(body)
                reply = provider.replies.pop(0)
                if reply.get("error"):
                    status, message = reply["error"]
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    error = {"message": message, "type": "BadRequestError"}
                    self.wfile.write(json.dumps({"error": error}).encode())
                    return
                stream = bool(body.get("stream"))
                kind = "text/event-stream" if stream else "application/json"
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.end_headers()
                if self.path.endswith("/messages"):
                    answer = _anthropic_events if stream else _anthropic_message
                else:
                    answer = _openai_events if stream else _openai_message
                for part in answer(reply, body):
                    if part is None:
                        time.sleep(reply.get("stall", 0))
                        continue
                    try:
                        self.wfile.write(part.encode())
                        self.wfile.flush()
                    except OSError:  # nobody listens any more
                        provider.hung_up += 1
                        return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.root = f"http://127.0.0.1:{self.server.server_port}"
        self.base = f"{self.root}/v1"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.thread.join()


def _counts(reply: dict, body: dict) -> tuple[int, int]:
    used = body["max_tokens"] if reply.get("finish") == "length" else 9
    return reply.get("usage", (9, used))


def _usage(reply: dict, body: dict) -> dict:
    asked, came = _counts(reply, body)
    return {
        "prompt_tokens": asked,
        "completion_tokens": came,
        "total_tokens": asked + came,
    }


def _message(reply: dict) -> dict:
    message = {"role": "assistant", "content": reply.get("content")}
    for key in ("reasoning", "tool_calls"):
        if reply.get(key):
            message[key] = reply[key]
    return message


def _openai_message(reply, body) -> list:
    choice = {
        "index": 0,
        "message": _message(reply),
        "finish_reason": reply.get("finish", "stop"),
    }
    answer = {
        "id": "c",
        "object": "chat.completion",
        "created": 1,
        "model": body["model"],
        "choices": [choice],
        "usage": _usage(reply, body),
    }
    return [None, json.dumps(answer)]


def _deltas(reply) -> list[dict]:
    """The answer in pieces, each text and each call's arguments in two."""
    found = []
    for key in ("reasoning", "content"):
        text = reply.get(key) or ""
        half = len(text) // 2
        found += [{key: part} for part in (text[:half], text[half:]) if part]
    for index, call in enumerate(reply.get("tool_calls") or []):
        written = call["function"]["arguments"]
        half = len(written) // 2
        start = {**call["function"], "arguments": written[:half]}
        found.append({"tool_calls": [{**call, "index": index, "function": start}]})
        rest = {"index": index, "function": {"arguments": written[half:]}}
        found.append({"tool_calls": [rest]})
    return found


def _openai_events(reply, body) -> list:
    head = {
        "id": "c",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": body["model"],
    }

    def line(**more) -> str:
        return f"data: {json.dumps({**head, **more})}\n\n"

    def choice(delta, reason=None) -> str:
        return line(choices=[{"index": 0, "delta": delta, "finish_reason": reason}])

    lines = [choice({"role": "assistant"}), *(choice(d) for d in _deltas(reply))]
    lines += [None, choice({}, reply.get("finish", "stop"))]
    # As vLLM and OpenAI do: counted only when the request asks for it.
    if (body.get("stream_options") or {}).get("include_usage"):
        lines.append(line(choices=[], usage=_usage(reply, body)))
    return [*lines, "data: [DONE]\n\n"]


def _anthropic_message(reply, body) -> list:
    asked, came = _counts(reply, body)
    content = []
    if reply.get("content"):
        content.append({"type": "text", "text": reply["content"]})
    answer = json.dumps(
        {
            "id": "m",
            "type": "message",
            "role": "assistant",
            "model": body["model"],
            "content": content,
            "stop_reason": STOP_REASONS[reply.get("finish", "stop")],
            "stop_sequence": None,
            "usage": {"input_tokens": asked, "output_tokens": came},
        }
    )
    return [answer]


def _anthropic_events(reply, body) -> list:
    message = json.loads(_anthropic_message(reply, body)[0])
    stop = message["stop_reason"]
    message |= {"content": [], "stop_reason": None}
    events = [{"type": "message_start", "message": message}]
    if reply.get("content"):
        text = {"type": "text_delta", "text": reply["content"]}
        events += [
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {"type": "text", "text": ""},
            },
            {"type": "content_block_delta", "index": 0, "delta": text},
            {"type": "content_block_stop", "index": 0},
        ]
    events += [
        {
            "type": "message_delta",
            "delta": {"stop_reason": stop, "stop_sequence": None},
            "usage": {"output_tokens": _counts(reply, body)[1]},
        },
        {"type": "message_stop"},
    ]
    return [f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events]


# EOF
