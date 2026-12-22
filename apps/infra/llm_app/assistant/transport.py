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
from typing import Any, Callable, Iterator
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .destinations import AssistantDestination

USER_AGENT = "SciTeX-Hub-Assistant/1.0"
TIMEOUT_SECONDS = 60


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
        detail: str = "",
    ):
        super().__init__(message)
        #: The provider's own words, for the turn's record only.
        self.detail = detail
        self.category = category
        self.status = status
        self.retry_after = retry_after


class ProviderError(Exception):
    """An HTTP error answer of the provider: status, its error object, headers."""

    def __init__(self, status: int, error: dict, headers, detail: str = ""):
        super().__init__(f"provider answered {status}")
        self.status = status
        self.error = error
        self.headers = headers
        self.detail = detail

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
            detail=self.detail,
        )

    def message(self) -> str:
        return str(self.error.get("message") or "")

    def is_malformed_tool_call(self) -> bool:
        """The model answered, but with a tool call the provider cannot parse."""
        return self.status == 400 and self.error.get("code") == "tool_use_failed"


_ORG = re.compile(r"organization `[^`]*`")
#: An error code, not a sentence.
_CODE = re.compile(r"[\w.-]{1,64}")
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


def _post(entry: AssistantDestination, payload: dict) -> dict:
    """POST one completion; a provider error answer becomes ProviderError (logged)."""
    try:
        with _open(_request(entry, payload, accept="application/json")) as response:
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
    """The provider's error answer, logged (its words stay in the log).

    A recording entry's words may quote what a person entered: the log gets
    their length, the turn's record gets the words.
    """
    answer = exc.read(4096)
    try:
        raw = json.loads(answer or b"{}")
    except ValueError:
        raw = {}
    error = raw.get("error") if isinstance(raw, dict) else None
    error = error if isinstance(error, dict) else {}
    if entry.record_turns:
        words = str(error.get("message") or "") or answer.decode("utf-8", "replace")
        words = _ORG.sub("organization <redacted>", words)
        code = str(error.get("code") or error.get("type") or "")
        logger.warning(
            "assistant provider %s answered %s %s: %d characters, on the turn's record",
            entry.provider,
            exc.code,
            code if _CODE.fullmatch(code) else "",
            len(words),
        )
        return ProviderError(exc.code, error, exc.headers, words)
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
    if entry.record_turns and not getattr(entry.recorder, "round_open", False):
        # The last guard, for any caller: this request is not on record.
        raise TransportError(category="not_recorded")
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


def _before_repeat(
    entry: AssistantDestination, added: dict | None = None, detail: str = ""
) -> None:
    """Before a request of the running turn is sent again: the approval is read
    again, and a message *added* to the request goes on its record first."""
    if entry.asked_by is None and entry.recorder is None:
        return
    from django.db import connection

    try:
        if entry.asked_by is not None and not entry.approved_for(entry.asked_by):
            raise TransportError(category="approval_required")
        if entry.recorder is not None and added is not None:
            entry.recorder.repeated(added, detail)
    finally:
        connection.close()  # this worker thread's own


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
    on_wait: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    """One non-streamed completion; returns the assistant message.

    A provider's per-minute limit (429, or 413 for one request larger than
    the limit) is waited out within ``wait_budget()`` seconds: the provider's
    retry-after when given, else an exponential backoff, with the reply
    budget shrunk to fit the limit when that helps. ``on_wait(seconds)`` is
    told before each wait, so the pane can say so. A malformed tool call is
    asked for once more, with ``MALFORMED_CALL_NOTE``.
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
    asked_again = False
    for attempt in range(RATE_LIMIT_ATTEMPTS):
        last = attempt == RATE_LIMIT_ATTEMPTS - 1
        try:
            body = _post(entry, payload)
            break
        except ProviderError as exc:
            if exc.is_malformed_tool_call() and not (asked_again or last):
                asked_again = True
                payload["messages"] = [*messages, MALFORMED_CALL_NOTE]
                _before_repeat(entry, MALFORMED_CALL_NOTE, exc.detail)
                continue
            retry = _rate_limit_retry(exc, payload, waited, attempt)
            if retry is None or last:
                raise exc.as_transport_error() from exc
            waited += retry
            if on_wait is not None:
                on_wait(retry)
            time.sleep(retry)
            _before_repeat(entry)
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
    """Stream text events: ``chunk`` ..., then ``done`` (or one ``error``).

    A provider that counts the request adds ``usage`` before ``done``.

    A per-minute limit before the first chunk is waited out as in
    ``complete``; each wait is a ``waiting`` event (``seconds``) first.
    """
    payload = {
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": True,
    }
    waited = 0.0
    for attempt in range(RATE_LIMIT_ATTEMPTS):
        try:
            response = _open(_request(entry, payload, accept="text/event-stream"))
            break
        except HTTPError as exc:
            failure = _provider_error(entry, exc)
            retry = _rate_limit_retry(failure, payload, waited, attempt)
            if retry is None or attempt == RATE_LIMIT_ATTEMPTS - 1:
                error = failure.as_transport_error()
                yield {
                    "type": "error",
                    "category": error.category,
                    "retry_after": error.retry_after,
                    # Only on a recording entry; _streamed keeps it from the browser.
                    **(
                        {"status": error.status, "detail": error.detail}
                        if error.detail
                        else {}
                    ),
                }
                return
            waited += retry
            yield {"type": "waiting", "seconds": retry}
            time.sleep(retry)
            try:
                _before_repeat(entry)
            except TransportError as exc:
                yield {"type": "error", "category": exc.category}
                return
        except (URLError, OSError):
            yield {"type": "error", "category": "unavailable"}
            return
    try:
        with response:
            yield from read_events(response)
    except (URLError, OSError, ValueError, KeyError, TypeError, AttributeError):
        yield {"type": "error", "error": "The configured AI endpoint failed."}


def read_events(lines) -> Iterator[dict[str, Any]]:
    """The events of a streamed completion's lines.

    The usage is the chunk's own ``usage``, or Groq's ``x_groq.usage``; the
    last one counts (some servers repeat a running count in every chunk).
    """
    usage = None
    for line in lines:
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            if usage:
                yield {"type": "usage", "usage": usage}
            yield {"type": "done"}
            return
        body = json.loads(data)
        usage = body.get("usage") or (body.get("x_groq") or {}).get("usage") or usage
        choices = body.get("choices") or []
        if choices and (text := (choices[0].get("delta") or {}).get("content")):
            yield {"type": "chunk", "text": text}
    yield {
        "type": "error",
        "error": "The configured AI endpoint ended the stream early.",
    }


# EOF
