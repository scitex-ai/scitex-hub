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
from threading import Event
from typing import Any, Callable, Iterator
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from . import reply_end, reply_limit
from .destinations import AssistantDestination

USER_AGENT = "SciTeX-Hub-Assistant/1.0"
TIMEOUT_SECONDS = reply_limit.ANSWER_SECONDS


#: Most attempts of one completion while the provider is at its per-minute limit.
RATE_LIMIT_ATTEMPTS = 10
#: The longest total wait for a provider limit within one completion
#: (rehearsal 4: users pressed Retry on Groq's per-minute limit; the pane now
#: waits it out). ``SCITEX_HUB_ASSISTANT_RATE_LIMIT_WAIT_SECONDS`` overrides.
RATE_LIMIT_MAX_WAIT_SECONDS = 90.0
#: First wait when the provider does not say how long; doubled each time.
RATE_LIMIT_BACKOFF_SECONDS = 2.0
RATE_LIMIT_BACKOFF_MAX_SECONDS = 20.0
#: Smallest reply budget worth asking for when the request is shrunk to fit.
MIN_REPLY_TOKENS = 256

#: Sent with the one repeat after the model wrote a tool call its provider
#: could not parse (dev, 2026-12-22: Groq's ``tool_use_failed`` on "a smooth
#: sine curve"). A long list of numbers that ran out of the reply budget breaks
#: off mid-JSON, so the same request again would mostly fail again.
MALFORMED_CALL_NOTE = {
    "role": "system",
    "content": (
        "Your last tool call was not valid JSON and was not run; it may have been "
        "cut off because it was too long. Call the tool again with complete, valid "
        "JSON and short arguments: at most about 40 numbers in a list, rounded to "
        "3 significant digits."
    ),
}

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

    def is_malformed_tool_call(self) -> bool:
        """The model answered, but with a tool call the provider cannot parse."""
        return self.status == 400 and self.error.get("code") == "tool_use_failed"

    def is_beyond_context(self) -> bool:
        """The request and the reply asked for do not fit the model together."""
        return self.status == 400 and bool(_BEYOND_CONTEXT.search(self.message()))


_ORG = re.compile(r"organization `[^`]*`")
_LIMITS = re.compile(r"Limit (\d+), Used (\d+), Requested (\d+)")
#: vLLM: "This model's maximum context length is ...", "'max_tokens' ... is too large".
_BEYOND_CONTEXT = re.compile(r"context length|max_tokens.{0,60}too large", re.I | re.S)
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


def wait_budget() -> float:
    """Seconds one completion may wait out a provider's per-minute limit."""
    from django.conf import settings

    try:
        return float(
            getattr(
                settings,
                "SCITEX_HUB_ASSISTANT_RATE_LIMIT_WAIT_SECONDS",
                RATE_LIMIT_MAX_WAIT_SECONDS,
            )
        )
    except (TypeError, ValueError):
        return RATE_LIMIT_MAX_WAIT_SECONDS


def _rate_limit_retry(
    exc: ProviderError, payload: dict, waited: float, attempt: int = 0
) -> float | None:
    """Seconds to wait before retrying, shrinking the reply budget if needed; or None.

    The provider's ``retry-after`` (or "try again in ...") when it gives one,
    else an exponential backoff; never past the wait budget.
    """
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
    elif exc.status == 413:
        return None  # too large, and nothing to shrink by
    wait = _retry_after(exc)
    if wait is None:
        wait = (
            0.0
            if shrunk
            else min(
                RATE_LIMIT_BACKOFF_SECONDS * 2**attempt, RATE_LIMIT_BACKOFF_MAX_SECONDS
            )
        )
    if waited + wait > wait_budget():
        return None
    return wait + 0.25


def _smaller_reply(exc: ProviderError, payload: dict, smallest: int) -> bool:
    """Whether to ask again, for a reply of *smallest* tokens (set in *payload*):
    a larger limit must not fail a request that the small one lets through."""
    if not exc.is_beyond_context() or payload["max_tokens"] <= smallest:
        return False
    payload["max_tokens"] = smallest
    return True


def _post(
    entry: AssistantDestination, payload: dict, timeout: float = TIMEOUT_SECONDS
) -> dict:
    """POST one completion; a provider error answer becomes ProviderError (logged)."""
    try:
        request = _request(entry, payload, accept="application/json")
        with _open(request, timeout) as response:
            return json.loads(response.read())
    except HTTPError as exc:
        raise _provider_error(entry, exc) from exc
    except TimeoutError as exc:
        raise TransportError(category="timeout") from exc
    except (URLError, OSError) as exc:
        if isinstance(getattr(exc, "reason", None), TimeoutError):
            raise TransportError(category="timeout") from exc
        raise TransportError(category="unavailable") from exc
    except ValueError as exc:
        raise TransportError() from exc


def _provider_error(entry: AssistantDestination, exc: HTTPError) -> ProviderError:
    """The provider's error answer, logged (its words stay in the log)."""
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
    return ProviderError(exc.code, error, exc.headers)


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


def _open(request: Request, timeout: float = TIMEOUT_SECONDS):
    return build_opener(ProxyHandler({}), _NoRedirect()).open(request, timeout=timeout)


def complete(
    entry: AssistantDestination,
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    max_tokens: int = 2048,
    temperature: float = 0.3,
    on_wait: Callable[[float], None] | None = None,
    stop: Event | None = None,
) -> dict[str, Any]:
    """One non-streamed completion; returns the assistant message.

    A provider's per-minute limit (429, or 413 for one request larger than
    the limit) is waited out within ``wait_budget()`` seconds: the provider's
    retry-after when given, else an exponential backoff, with the reply
    budget shrunk to fit the limit when that helps. ``on_wait(seconds)`` is
    told before each wait, so the pane can say so. A malformed tool call is
    asked for once more, with ``MALFORMED_CALL_NOTE``. Setting ``stop`` ends a wait
    and sends nothing more.

    A message that ended at the output limit carries ``cut_off`` (``limit``,
    ``tool_call``: it stopped inside a tool call), see ``reply_end``.
    """
    smallest = reply_limit.small_limit()
    payload: dict[str, Any] = {
        "messages": messages,
        "max_tokens": reply_limit.fitted(entry, max_tokens, smallest, messages, tools),
        "temperature": temperature,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    stop = stop or Event()
    waited = 0.0
    asked_again = False
    for attempt in range(RATE_LIMIT_ATTEMPTS):
        if stop.is_set():
            raise TransportError(category="cancelled")
        last = attempt == RATE_LIMIT_ATTEMPTS - 1
        try:
            timeout = reply_limit.answer_seconds(entry, payload["max_tokens"])
            body = _post(entry, payload, timeout)
            break
        except ProviderError as exc:
            if exc.is_malformed_tool_call() and not (asked_again or last):
                asked_again = True
                payload["messages"] = [*messages, MALFORMED_CALL_NOTE]
                continue
            if not last and _smaller_reply(exc, payload, smallest):
                continue
            retry = _rate_limit_retry(exc, payload, waited, attempt)
            if retry is None or last:
                raise exc.as_transport_error() from exc
            waited += retry
            if on_wait is not None:
                on_wait(retry)
            if stop.wait(retry):
                raise TransportError(category="cancelled") from None
    try:
        choice = body["choices"][0]
        message = choice["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise TransportError("The configured AI endpoint failed.") from exc
    if not isinstance(message, dict):
        raise TransportError("The configured AI endpoint failed.")
    usage = body.get("usage") if isinstance(body, dict) else None
    if isinstance(usage, dict):
        # The provider's count for this round, logged per step (not sent on).
        message = {**message, "usage": usage}
    if reply_end.cut_off(choice.get("finish_reason")):
        message = _as_cut_off(entry, message, payload["max_tokens"])
    return message


def _as_cut_off(entry: AssistantDestination, message: dict, limit: int) -> dict:
    """*message*, which ended at *limit*: what can be read of it, the tool call it
    broke off in, and ``cut_off``. Logged without its content."""
    content = message.get("content")
    text, broken = reply_end.split_text(content if isinstance(content, str) else "")
    calls = [c for c in message.get("tool_calls") or [] if isinstance(c, dict)]
    if broken is not None:
        calls.append(broken)
    in_call = any(
        reply_end.whole_arguments((c.get("function") or {}).get("arguments"), cut=True)
        is None
        for c in calls
    )
    visible = bool(text.strip())
    reply_end.log_cut_off(entry.model, limit, visible=visible, tool_call=in_call)
    cut = {"limit": limit, "tool_call": in_call}
    return {**message, "content": text, "tool_calls": calls, "cut_off": cut}


def stream(
    entry: AssistantDestination,
    messages: list[dict],
    *,
    max_tokens: int = 2048,
    temperature: float = 0.7,
    stop: Event | None = None,
) -> Iterator[dict[str, Any]]:
    """Stream text events: ``chunk`` ..., then ``done`` (or one ``error``).

    A provider that counts the request adds ``usage`` before ``done``; an answer
    that ended at the output limit has ``cut_off`` (``visible``) before that.

    A per-minute limit before the first chunk is waited out as in
    ``complete``; each wait is a ``waiting`` event (``seconds``) first. Setting
    ``stop`` ends a wait and sends nothing more.
    """
    smallest = reply_limit.small_limit(streamed=True)
    payload = {
        "messages": messages,
        "max_tokens": reply_limit.fitted(entry, max_tokens, smallest, messages),
        "temperature": temperature,
        "stream": True,
    }
    stop = stop or Event()
    waited = 0.0
    for attempt in range(RATE_LIMIT_ATTEMPTS):
        if stop.is_set():
            return
        try:
            response = _open(_request(entry, payload, accept="text/event-stream"))
            break
        except HTTPError as exc:
            failure = _provider_error(entry, exc)
            if _smaller_reply(failure, payload, smallest):
                continue
            retry = _rate_limit_retry(failure, payload, waited, attempt)
            if retry is None or attempt == RATE_LIMIT_ATTEMPTS - 1:
                error = failure.as_transport_error()
                yield {
                    "type": "error",
                    "category": error.category,
                    "retry_after": error.retry_after,
                }
                return
            waited += retry
            yield {"type": "waiting", "seconds": retry}
            if stop.wait(retry):
                return
        except (URLError, OSError):
            yield {"type": "error", "category": "unavailable"}
            return
    try:
        with response:
            for event in read_events(response):
                if event["type"] == reply_end.CUT_OFF:
                    limit, visible = payload["max_tokens"], event["visible"]
                    reply_end.log_cut_off(entry.model, limit, visible=visible)
                yield event
    except (URLError, OSError, ValueError, KeyError, TypeError, AttributeError):
        yield {"type": "error", "error": "The configured AI endpoint failed."}


def read_events(lines) -> Iterator[dict[str, Any]]:
    """The events of a streamed completion's lines.

    The usage is the chunk's own ``usage``, or Groq's ``x_groq.usage``; the
    last one counts (some servers repeat a running count in every chunk).
    """
    usage, reason, visible = None, None, False
    for line in lines:
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            if reply_end.cut_off(reason):
                yield {"type": reply_end.CUT_OFF, "visible": visible}
            if usage:
                yield {"type": "usage", "usage": usage}
            yield {"type": "done"}
            return
        body = json.loads(data)
        usage = body.get("usage") or (body.get("x_groq") or {}).get("usage") or usage
        choices = body.get("choices") or []
        if not choices:
            continue
        reason = choices[0].get("finish_reason") or reason
        if text := (choices[0].get("delta") or {}).get("content"):
            visible = visible or bool(text.strip())
            yield {"type": "chunk", "text": text}
    yield {
        "type": "error",
        "error": "The configured AI endpoint ended the stream early.",
    }


# EOF
