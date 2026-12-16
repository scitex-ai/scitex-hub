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
import logging
import re
import time
from typing import Any, Iterator
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .destinations import AssistantDestination

USER_AGENT = "SciTeX-Hub-Assistant/1.0"
TIMEOUT_SECONDS = 60


#: Attempts of one completion when the provider asks to wait (tokens per minute).
RATE_LIMIT_ATTEMPTS = 4
#: The longest total wait for a provider limit within one completion.
RATE_LIMIT_MAX_WAIT_SECONDS = 45.0
#: Smallest reply budget worth asking for when the request is shrunk to fit.
MIN_REPLY_TOKENS = 256

logger = logging.getLogger(__name__)


class TransportError(Exception):
    """The destination failed; the message is safe to show.

    ``category`` is what the pane tells the user: ``rate_limited`` (the
    provider's per-minute limit), ``too_large`` (one request over it),
    ``timeout``, ``unavailable`` (5xx / network) or ``provider``.
    """

    def __init__(
        self,
        message: str = "The configured AI endpoint failed.",
        *,
        category: str = "provider",
        status: int | None = None,
        retry_after: float | None = None,
    ):
        super().__init__(message)
        self.category = category
        self.status = status
        self.retry_after = retry_after


class ProviderError(Exception):
    """An HTTP error answer of the provider: status, its error object, headers."""

    def __init__(self, status: int, error: dict, headers):
        super().__init__(f"provider answered {status}")
        self.status = status
        self.error = error
        self.headers = headers

    def as_transport_error(self) -> TransportError:
        code = str(self.error.get("code") or self.error.get("type") or "")
        if self.status == 413 or "too large" in self.message().lower():
            category = "too_large"
        elif self.status == 429 or "rate_limit" in code:
            category = "rate_limited"
        elif self.status >= 500:
            category = "unavailable"
        else:
            category = "provider"
        return TransportError(
            category=category,
            status=self.status,
            retry_after=_retry_after(self),
        )

    def message(self) -> str:
        return str(self.error.get("message") or "")


_ORG = re.compile(r"organization `[^`]*`")
_LIMITS = re.compile(r"Limit (\d+), Used (\d+), Requested (\d+)")
_TRY_AGAIN = re.compile(r"try again in (?:(\d+)m)?([\d.]+)s")


def _retry_after(exc: ProviderError) -> float | None:
    header = (exc.headers.get("retry-after") if exc.headers else None) or ""
    try:
        return max(0.0, float(header))
    except ValueError:
        pass
    found = _TRY_AGAIN.search(exc.message())
    if found:
        return int(found.group(1) or 0) * 60 + float(found.group(2))
    return None


def _rate_limit_retry(exc: ProviderError, payload: dict, waited: float) -> float | None:
    """Seconds to wait before retrying, shrinking the reply budget if needed; or None."""
    if exc.status not in (413, 429):
        return None
    limits = _LIMITS.search(exc.message())
    shrunk = False
    if limits:
        limit, used, requested = (int(v) for v in limits.groups())
        # The reply budget counts against the limit too: ask for less so the
        # request fits the limit, and the window once earlier requests age out.
        prompt = requested - int(payload.get("max_tokens") or 0)
        fit = limit - prompt - 64
        if fit < MIN_REPLY_TOKENS:
            return None
        if fit < int(payload.get("max_tokens") or 0):
            payload["max_tokens"] = fit
            shrunk = True
        if requested > limit and not shrunk:
            return None
    wait = _retry_after(exc)
    if wait is None:
        wait = 0.0 if shrunk else (2.0 if limits else None)
    if wait is None or waited + wait > RATE_LIMIT_MAX_WAIT_SECONDS:
        return None
    return wait + 0.25


def _post(entry: AssistantDestination, payload: dict) -> dict:
    """POST one completion; a provider error answer becomes ProviderError (logged)."""
    try:
        with _open(_request(entry, payload, accept="application/json")) as response:
            return json.loads(response.read())
    except HTTPError as exc:
        try:
            raw = json.loads(exc.read(4096) or b"{}")
        except ValueError:
            raw = {}
        error = raw.get("error") if isinstance(raw, dict) else None
        error = error if isinstance(error, dict) else {}
        # The provider's own words, for the log only (never the browser);
        # the account's organization id is left out.
        logger.warning(
            "assistant provider %s answered %s %s: %s",
            entry.provider,
            exc.code,
            error.get("code") or error.get("type") or "",
            _ORG.sub("organization <redacted>", str(error.get("message") or ""))[:300],
        )
        raise ProviderError(exc.code, error, exc.headers) from exc
    except TimeoutError as exc:
        raise TransportError(category="timeout") from exc
    except (URLError, OSError) as exc:
        if isinstance(getattr(exc, "reason", None), TimeoutError):
            raise TransportError(category="timeout") from exc
        raise TransportError(category="unavailable") from exc
    except ValueError as exc:
        raise TransportError() from exc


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
    """One non-streamed completion; returns the assistant message.

    A provider limit on tokens per minute (429, or 413 for one request
    larger than the limit) is waited out when the provider says how long
    (at most ``RATE_LIMIT_MAX_WAIT_SECONDS``), with the reply budget shrunk
    to fit the limit when the request itself is what is too large.
    """
    payload: dict[str, Any] = {
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    waited = 0.0
    for attempt in range(RATE_LIMIT_ATTEMPTS):
        try:
            body = _post(entry, payload)
            break
        except ProviderError as exc:
            retry = _rate_limit_retry(exc, payload, waited)
            if retry is None or attempt == RATE_LIMIT_ATTEMPTS - 1:
                raise exc.as_transport_error() from exc
            waited += retry
            time.sleep(retry)
    try:
        message = body["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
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
