"""An AI provider that ends its answers where the test says: a real HTTP server.

``LimitedProvider`` speaks the OpenAI chat-completions protocol (vLLM, Groq,
OpenAI) and, under ``/v1/messages``, Anthropic's; whole and streamed. A reply is
a dict: ``content``, ``reasoning`` (thinking the server keeps apart, as vLLM's
reasoning parser does), ``tool_calls``, ``finish`` (the OpenAI word; Anthropic's
is derived from it) or ``error`` (status, message).
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

#: What Anthropic calls each OpenAI finish reason.
STOP_REASONS = {"length": "max_tokens", "stop": "end_turn", "tool_calls": "tool_use"}
USAGE = {"prompt_tokens": 9, "completion_tokens": 9, "total_tokens": 18}


def cut_call(name: str, arguments: str, call_id: str = "c1") -> dict:
    """A tool call as the model had written it when it was stopped."""
    function = {"name": name, "arguments": arguments}
    return {"id": call_id, "type": "function", "function": function}


class LimitedProvider:
    def __init__(self, replies):
        self.replies = list(replies)
        #: The request bodies, in order.
        self.requests = []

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
                self.wfile.write(answer(reply, body["model"]).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.root = f"http://127.0.0.1:{self.server.server_port}"
        self.base = f"{self.root}/v1"
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.thread.join()


def _message(reply: dict) -> dict:
    message = {"role": "assistant", "content": reply.get("content")}
    for key in ("reasoning", "tool_calls"):
        if reply.get(key):
            message[key] = reply[key]
    return message


def _openai_message(reply, model) -> str:
    choice = {
        "index": 0,
        "message": _message(reply),
        "finish_reason": reply.get("finish", "stop"),
    }
    return json.dumps(
        {
            "id": "c",
            "object": "chat.completion",
            "created": 1,
            "model": model,
            "choices": [choice],
            "usage": USAGE,
        }
    )


def _openai_events(reply, model) -> str:
    delta = _message(reply)
    if delta.get("tool_calls"):
        delta["tool_calls"] = [
            {"index": i, **call} for i, call in enumerate(delta["tool_calls"])
        ]
    head = {
        "id": "c",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": model,
    }
    choices = (
        {"index": 0, "delta": delta, "finish_reason": None},
        {"index": 0, "delta": {}, "finish_reason": reply.get("finish", "stop")},
    )
    lines = [f"data: {json.dumps({**head, 'choices': [c]})}\n\n" for c in choices]
    return "".join(lines) + "data: [DONE]\n\n"


def _anthropic_message(reply, model) -> str:
    content = []
    if reply.get("content"):
        content.append({"type": "text", "text": reply["content"]})
    return json.dumps(
        {
            "id": "m",
            "type": "message",
            "role": "assistant",
            "model": model,
            "content": content,
            "stop_reason": STOP_REASONS[reply.get("finish", "stop")],
            "stop_sequence": None,
            "usage": {"input_tokens": 9, "output_tokens": 9},
        }
    )


def _anthropic_events(reply, model) -> str:
    message = json.loads(_anthropic_message(reply, model))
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
            "usage": {"output_tokens": 9},
        },
        {"type": "message_stop"},
    ]
    return "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)


# EOF
