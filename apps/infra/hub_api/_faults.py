"""Whose fault a failed call was, in one form for every operation.

An answer that says "503, compute.unavailable" leaves a person, and an AI that
asks for one, to guess whether the request was wrong, whether to try again and
whether it cost money. Every problem (RFC 9457) this Hub answers, over REST and
as an MCP tool result, therefore says it:

* ``fault``: ``"server"`` when the call failed on our side (a service is off, a
  worker is gone, a limit of ours, an upstream service), else ``"caller"``;
* ``retryable``: whether the same call may succeed later;
* and, for a fault on our side only, ``charged: false`` and ``message``, one
  sentence an assistant can pass on. ``detail`` stays the technical reason.

That nothing is charged is kept by the ledger (``spend_app.credits.meter``
books a call that ended in a 5xx at zero, ``credits.give_back`` returns the
price of an accepted job that a fault of ours ended), not by this text.

The error inside a finished job (``job.error``, ``data.error``) is a problem
too and gets the same fields. ``Retry-After`` stands on an answer about our own
fault only where the time is known.
"""

from __future__ import annotations

import functools
import json
import logging
import uuid

from django.http import HttpResponse

logger = logging.getLogger("scitex")

SERVER, CALLER = "server", "caller"
#: Refusals with a 4xx status whose reason is on our side.
OUR_REFUSALS = frozenset({"host.free_budget_exhausted"})
#: Our own faults whose Retry-After is a known time, not a guess.
KNOWN_WAIT = frozenset({"host.free_budget_exhausted"})
MESSAGE = "This was not done because of a fault on our side. Nothing was charged."


def is_problem(body) -> bool:
    return (
        isinstance(body, dict)
        and isinstance(body.get("code"), str)
        and isinstance(body.get("status"), int)
        and body["status"] >= 400
    )


def fault_of(problem: dict) -> str:
    ours = problem["status"] >= 500 or problem["code"] in OUR_REFUSALS
    return SERVER if ours else CALLER


def with_fault(problem: dict) -> dict:
    """*problem* with the fields above (a leaf's own ``retryable`` is kept)."""
    fault = fault_of(problem)
    out = {**problem, "fault": fault, "retryable": bool(problem.get("retryable"))}
    if fault == SERVER:
        out.update(charged=False, message=MESSAGE)
    return out


def _job_error(holder: dict) -> dict:
    """*holder* (a job, or its result) with the fields on its ``error``."""
    error = holder.get("error")
    if not is_problem(error):
        return holder
    if fault_of(error) == SERVER:
        from apps.infra.spend_app.credits import give_back

        # Before the answer says that nothing was charged.
        give_back.settle_compile(holder.get("job_id") or holder.get("id"))
    return {**holder, "error": with_fault(error)}


def finished(body):
    """The JSON *body* of an answer, as it goes out."""
    if is_problem(body):
        return with_fault(body)
    if isinstance(body, dict):
        for name in ("job", "data"):
            if isinstance(body.get(name), dict):
                body = {**body, name: _job_error(body[name])}
    return body


def _crashed(request) -> HttpResponse:
    """The problem for an exception nothing else answered (never a page)."""
    from scitex_sdk.app.api_exec import problem_from

    request_id = uuid.uuid4().hex
    logger.exception("%s %s failed (%s)", request.method, request.path, request_id)
    problem = problem_from(RuntimeError())
    response = HttpResponse(
        json.dumps(with_fault(problem.body(request_id))),
        status=problem.status,
        content_type="application/problem+json",
    )
    response["X-Request-Id"] = request_id
    return response


def told(view):
    """*view* of an operation, its answers in the form above."""

    @functools.wraps(view)
    def answer(request, *args, **kwargs):
        try:
            response = view(request, *args, **kwargs)
            if "json" not in response.get("Content-Type", "") or not response.content:
                return response
            before = json.loads(response.content)
            body = finished(before)
        except Exception:  # noqa: BLE001 - a caller gets a problem, never a page
            return _crashed(request)
        if body is not before:
            response.content = json.dumps(body).encode()
        if (
            is_problem(body)
            and body["fault"] == SERVER
            and body["code"] not in KNOWN_WAIT
            and response.has_header("Retry-After")
        ):
            del response["Retry-After"]
        return response

    return answer


def guarded(pattern):
    """The URL *pattern* of an operation with :func:`told` around its view."""
    pattern.callback = told(pattern.callback)
    return pattern


__all__ = [
    "CALLER",
    "MESSAGE",
    "SERVER",
    "fault_of",
    "finished",
    "guarded",
    "is_problem",
    "told",
    "with_fault",
]


# EOF
