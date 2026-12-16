"""An OpenAI-compatible chat-completions client for the assistant's destinations.

Same guarantees as the SDK's configured backend: the request goes to the
listed ``api_base`` only (no process-wide proxy, no redirect followed), and
provider error text never reaches the browser. Two differences: the key is the
one the listed destination names, and a request may carry tool definitions.

A User-Agent is sent because some providers' edge (Groq behind Cloudflare)
refuses the default ``Python-urllib`` agent with 403/1010.
"""

from __future__ import annotations

import json
from typing import Any, Iterator
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .destinations import AssistantDestination

USER_AGENT = "SciTeX-Hub-Assistant/1.0"
TIMEOUT_SECONDS = 60


class TransportError(Exception):
    """The destination failed; the message is safe to show."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request(entry: AssistantDestination, payload: dict, *, accept: str) -> Request:
    headers = {
        "Content-Type": "application/json",
        "Accept": accept,
        "User-Agent": USER_AGENT,
    }
    key = entry.api_key()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return Request(
        f"{entry.api_base}/chat/completions",
        data=json.dumps({"model": entry.model, **payload}).encode(),
        headers=headers,
    )


def _open(request: Request):
    return build_opener(ProxyHandler({}), _NoRedirect()).open(
        request, timeout=TIMEOUT_SECONDS
    )


def complete(
    entry: AssistantDestination,
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    max_tokens: int = 2048,
    temperature: float = 0.3,
) -> dict[str, Any]:
    """One non-streamed completion; returns the assistant message."""
    payload: dict[str, Any] = {
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    try:
        with _open(_request(entry, payload, accept="application/json")) as response:
            body = json.loads(response.read())
        message = body["choices"][0]["message"]
    except (URLError, OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise TransportError("The configured AI endpoint failed.") from exc
    if not isinstance(message, dict):
        raise TransportError("The configured AI endpoint failed.")
    usage = body.get("usage") if isinstance(body, dict) else None
    if isinstance(usage, dict):
        # The provider's count for this round, logged per step (not sent on).
        message = {**message, "usage": usage}
    return message


def stream(
    entry: AssistantDestination,
    messages: list[dict],
    *,
    max_tokens: int = 2048,
    temperature: float = 0.7,
) -> Iterator[dict[str, Any]]:
    """Stream text events: ``chunk`` ..., then ``done`` (or one ``error``)."""
    payload = {
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": True,
    }
    try:
        with _open(_request(entry, payload, accept="text/event-stream")) as response:
            for line in response:
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    yield {"type": "done"}
                    return
                choices = json.loads(data).get("choices") or []
                if choices and (text := (choices[0].get("delta") or {}).get("content")):
                    yield {"type": "chunk", "text": text}
    except (URLError, OSError, ValueError, KeyError, TypeError, AttributeError):
        yield {"type": "error", "error": "The configured AI endpoint failed."}
        return
    yield {
        "type": "error",
        "error": "The configured AI endpoint ended the stream early.",
    }


# EOF
