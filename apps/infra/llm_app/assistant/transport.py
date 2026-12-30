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
import uuid
from http.client import HTTPException
from threading import Event
from typing import Any, Callable, Iterator
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from . import reply_end, reply_limit
from .destinations import AssistantDestination
from .provider_errors import (
    LIMITS,
    ORG,
    ProviderError,
    TransportError,
    retry_after_of,
)
from .round_stream import RoundStream

USER_AGENT = "SciTeX-Hub-Assistant/1.0"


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

#: Sent with the one repeat of an answer that called a tool where there is none.
NO_TOOLS_NOTE = {
    "role": "system",
    "content": "There are no tools in this chat. Call none; answer in plain words.",
}

logger = logging.getLogger(__name__)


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
    limits = LIMITS.search(exc.message())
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
    wait = retry_after_of(exc)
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


#: A gateway's answers while no engine stands behind it: nothing was generated.
NO_ENGINE = (502, 503)
#: Waits while it comes back: 1, 2, 4, 8, 8, ... seconds.
GAP_BACKOFF_MAX_SECONDS = 8.0


def _gap_retry(
    entry: AssistantDestination, status: int, waited: float, attempt: int
) -> float | None:
    """Seconds until *entry* is asked again in a gap between its engines, or None.

    ``serving`` waits out a gap it sees before the turn, but it remembers "up" for
    a while: a question inside the gap is sent, refused, and waited out here. Only
    for an entry with ``wait_through_gap_seconds``, only that long, the same model.
    """
    if status not in NO_ENGINE:
        return None
    left = entry.wait_through_gap_seconds - waited
    if left <= 0:
        return None
    return min(2.0**attempt, GAP_BACKOFF_MAX_SECONDS, left)


def _after_a_break(
    entry: AssistantDestination,
    exc: TransportError,
    came: RoundStream,
    waited: float,
    attempt: int,
) -> float | None:
    """The same when the connection itself was lost, or None.

    A change of the engine also cuts the answers that are being written. The text
    of a round is shown, and its tool calls run, only when all of it is there: a
    round that broke off can be asked for again, and nobody sees two halves.
    """
    if exc.category != "unavailable" or came.out_of_time:
        return None
    return _gap_retry(entry, NO_ENGINE[0], waited, attempt)


def _smaller_reply(exc: ProviderError, payload: dict, smallest: int) -> bool:
    """Whether to ask again, for a reply of *smallest* tokens (set in *payload*):
    a larger limit must not fail a request that the small one lets through."""
    if not exc.asks_for_too_much() or payload["max_tokens"] <= smallest:
        return False
    payload["max_tokens"] = smallest
    return True


def _post(entry: AssistantDestination, payload: dict, stop, came: RoundStream) -> dict:
    """POST one completion; a provider error answer becomes ProviderError (logged).

    A model of our own is asked for a stream, put together in *came*."""
    try:
        if entry.self_hosted:
            return _read_round(entry, payload, stop, came)
        request = _request(entry, payload, accept="application/json")
        with _open(entry, request) as response:
            return json.loads(response.read())
    except HTTPError as exc:
        raise _provider_error(entry, exc) from exc
    except TimeoutError as exc:
        raise TransportError(category="timeout") from exc
    except (URLError, OSError, HTTPException) as exc:
        if isinstance(getattr(exc, "reason", None), TimeoutError):
            raise TransportError(category="timeout") from exc
        raise TransportError(category="unavailable") from exc
    except ValueError as exc:
        raise TransportError() from exc


def _streamed(entry: AssistantDestination, payload: dict) -> dict:
    """*payload* as a request for a stream. A model of our own is asked to count its
    tokens at the end: only the count tells a full context from a long answer
    (``reply_end.why_cut``), and the pane shows and records it."""
    counted = {"stream_options": {"include_usage": True}} if entry.self_hosted else {}
    return {**payload, "stream": True, **counted}


#: How long the rest of a stream may take after its last event.
END_SECONDS = 1.0


def _read_to_the_end(response) -> None:
    """Read what follows ``[DONE]``: the end of the body, a few bytes.

    Closed right at ``[DONE]``, the connection breaks while the server is still
    ending the answer. Our gateway then took it for running and let the next
    question of the same conversation wait without end (2026-12-24). The answer is
    complete here, so nothing that happens now matters to it.
    """
    try:
        response.fp.raw._sock.settimeout(END_SECONDS)
        while response.read(4096):
            pass
    except (AttributeError, OSError, HTTPException, ValueError):
        pass


def _read_round(entry, payload: dict, stop: Event, came: RoundStream) -> dict:
    """One streamed round as the body of one that is not; ends when *stop* is set."""
    request = _request(entry, _streamed(entry, payload), accept="text/event-stream")
    with _open(entry, request) as response:
        for line in response:
            if stop.is_set():
                raise TransportError(category="cancelled")
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                _read_to_the_end(response)
                return came.body()
            came.read(data)
    if came.reason is None:
        raise TransportError(category="unavailable")  # it broke off
    return came.body()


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
        ORG.sub("organization <redacted>", str(error.get("message") or ""))[:300],
    )
    return ProviderError(exc.code, error, exc.headers)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _thinking(entry: AssistantDestination) -> dict:
    """vLLM's limit for the thinking; only for an entry that names one."""
    if entry.thinking_tokens <= 0:
        return {}
    return {"thinking_token_budget": entry.thinking_tokens}


def _sampling(temperature: float | None) -> dict:
    """``None`` leaves the choice to the server."""
    return {} if temperature is None else {"temperature": temperature}


def _request(entry: AssistantDestination, payload: dict, *, accept: str) -> Request:
    headers = {
        "Content-Type": "application/json",
        "Accept": accept,
        "User-Agent": USER_AGENT,
    }
    key = entry.api_key()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if entry.self_hosted:
        # Our gateway runs one request per session, and else guesses the session
        # from how the messages begin: two people would wait for each other.
        headers["X-Session-Id"] = uuid.uuid4().hex
    return Request(
        f"{entry.api_base}/chat/completions",
        data=json.dumps({"model": entry.model, **_thinking(entry), **payload}).encode(),
        headers=headers,
    )


def _open(entry: AssistantDestination, request: Request):
    return build_opener(ProxyHandler({}), _NoRedirect()).open(
        request, timeout=reply_limit.silence_seconds(entry)
    )


def complete(
    entry: AssistantDestination,
    messages: list[dict],
    *,
    tools: list[dict] | None = None,
    max_tokens: int = 2048,
    temperature: float | None = 0.3,
    on_wait: Callable[[float], None] | None = None,
    stop: Event | None = None,
    came: RoundStream | None = None,
) -> dict[str, Any]:
    """One completion; returns the whole assistant message.

    A provider's per-minute limit (429, or 413 for one request larger than
    the limit) is waited out within ``wait_budget()`` seconds: the provider's
    retry-after when given, else an exponential backoff, with the reply
    budget shrunk to fit the limit when that helps. ``on_wait(seconds)`` is
    told before each wait, so the pane can say so. A malformed tool call is
    asked for once more, with ``MALFORMED_CALL_NOTE``. Setting ``stop`` ends a wait
    and sends nothing more.

    A message that ended before the model was done carries ``cut_off``: the
    ``limit``, ``why`` (``reply_end``) and ``tool_call``, whether it holds a call.
    So does the answer to a request the model cannot read at all. *came* shows
    another thread how far a streamed one is.
    """
    smallest = reply_limit.small_limit()
    payload: dict[str, Any] = {
        "messages": messages,
        "max_tokens": max_tokens,
        **_sampling(temperature),
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    stop, came = stop or Event(), came or RoundStream()
    waited = 0.0
    asked_again = broke_off = False
    for attempt in range(RATE_LIMIT_ATTEMPTS):
        if stop.is_set():
            raise TransportError(category="cancelled")
        last = attempt == RATE_LIMIT_ATTEMPTS - 1
        try:
            body = _post(entry, payload, stop, came)
            break
        except ProviderError as exc:
            if exc.is_malformed_tool_call() and not (asked_again or last):
                asked_again = True
                payload["messages"] = [*messages, MALFORMED_CALL_NOTE]
                continue
            if not last and _smaller_reply(exc, payload, smallest):
                continue
            if exc.is_beyond_context():
                message = as_cut_off(entry, {}, max_tokens, reply_end.CONTEXT)
                message["cut_off"]["refused"] = True  # nothing was generated
                return message
            retry = _rate_limit_retry(exc, payload, waited, attempt)
            if retry is None:
                retry = _gap_retry(entry, exc.status, waited, attempt)
            if retry is None or last:
                raise exc.as_transport_error() from exc
            waited += retry
            if on_wait is not None:
                on_wait(retry)
            if stop.wait(retry):
                raise TransportError(category="cancelled") from None
        except TransportError as exc:
            retry = _after_a_break(entry, exc, came, waited, attempt)
            # One long answer is written at most twice.
            if retry is None or last or (broke_off and came.has_begun()):
                raise
            broke_off = broke_off or came.has_begun()
            came.start_again()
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
    if reply_end.cut_off(reason := choice.get("finish_reason")):
        limit = payload["max_tokens"]
        why = reply_end.why_cut(reason, usage, limit, entry.context_window())
        message = as_cut_off(entry, message, limit, why)
    return message


def as_cut_off(
    entry: AssistantDestination, message: dict, limit: int, why: str
) -> dict:
    """*message*, which ended before the model was done: what can be read of it, its
    tool calls (none may run) and ``cut_off``. Logged without its content."""
    content = message.get("content")
    text, in_text, broken = reply_end.split_text(
        content if isinstance(content, str) else ""
    )
    calls = [c for c in message.get("tool_calls") or [] if isinstance(c, dict)]
    if broken is not None:
        calls.append(broken)
    cut = {"limit": limit, "tool_call": bool(calls) or in_text, "why": why}
    visible = bool(text.strip())
    reply_end.log_cut_off(
        entry.model, limit, visible=visible, tool_call=cut["tool_call"], why=why
    )
    return {**message, "content": text, "tool_calls": calls, "cut_off": cut}


def stream(
    entry: AssistantDestination,
    messages: list[dict],
    *,
    max_tokens: int = 2048,
    temperature: float | None = 0.7,
    stop: Event | None = None,
) -> Iterator[dict[str, Any]]:
    """Stream text events: ``chunk`` ..., then ``done`` (or one ``error``).

    A provider that counts the request adds ``usage`` before ``done``; an answer
    that ended before the model was done has ``cut_off`` (``visible``, ``why``)
    before that.

    A per-minute limit before the first chunk is waited out as in
    ``complete``; each wait is a ``waiting`` event (``seconds``) first. Setting
    ``stop`` ends a wait and sends nothing more.
    """
    smallest = reply_limit.small_limit(streamed=True)
    payload = {
        "messages": messages,
        "max_tokens": max_tokens,
        **_sampling(temperature),
    }
    payload = _streamed(entry, payload)
    stop = stop or Event()
    waited, asked_again = 0.0, False
    for attempt in range(RATE_LIMIT_ATTEMPTS):
        if stop.is_set():
            return
        try:
            request = _request(entry, payload, accept="text/event-stream")
            response = _open(entry, request)
            break
        except HTTPError as exc:
            failure = _provider_error(entry, exc)
            if failure.is_malformed_tool_call() and not asked_again:
                asked_again = True
                payload["messages"] = [*messages, NO_TOOLS_NOTE]
                continue
            if _smaller_reply(failure, payload, smallest):
                continue
            if failure.is_beyond_context():
                yield cut_off(entry, max_tokens, reply_end.CONTEXT, visible=False)
                yield {"type": "done"}
                return
            retry = _rate_limit_retry(failure, payload, waited, attempt)
            if retry is None:
                retry = _gap_retry(entry, failure.status, waited, attempt)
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
                    limit, window = payload["max_tokens"], entry.context_window()
                    why = reply_end.why_cut(
                        event["reason"], event["usage"], limit, window
                    )
                    event = cut_off(entry, limit, why, visible=event["visible"])
                if event["type"] == "done":
                    _read_to_the_end(response)
                yield event
    except TimeoutError:
        yield {"type": "error", "category": "timeout"}
    except (
        URLError,
        OSError,
        HTTPException,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ):
        yield {"type": "error", "error": "The configured AI endpoint failed."}


def cut_off(entry: AssistantDestination, limit: int, why: str, *, visible: bool):
    """The ``cut_off`` event of a streamed answer, counted."""
    reply_end.log_cut_off(entry.model, limit, visible=visible, why=why)
    return {"type": reply_end.CUT_OFF, "visible": visible, "why": why}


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
                cut = {"visible": visible, "reason": reason, "usage": usage}
                yield {"type": reply_end.CUT_OFF, **cut}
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
