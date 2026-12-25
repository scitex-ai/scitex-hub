"""Whose fault a failed call was, in one form for every operation.

An answer that says "503, compute.unavailable" leaves a person, and an AI that
asks for one, to guess whether the request was wrong, whether to try again and
whether it cost money. Every problem (RFC 9457) this Hub answers, over REST and
as an MCP tool result, therefore says it:

* ``fault``: ``"server"`` when the call failed on our side (a service is off, a
  worker is gone, a limit of ours, an upstream service), else ``"caller"``;
* ``retryable``: whether the same call may succeed later;
* ``charged``: whether it cost something, as the ledger has it
  (``spend_app.credits.charged``), with the amount in ``charged_usd``;
* ``message``, for a fault on our side only: one sentence an assistant can pass
  on. ``detail`` stays the technical reason.

A fault on our side is never charged: ``spend_app.credits.meter`` books a call
that ended in a 5xx at zero, and ``credits.give_back`` returns the price of an
accepted job that a fault of ours ended.

The error inside a finished job (``job.error``, ``data.error``) is a problem
too and gets the same fields. A PDF compile over its time and one over its size
come with one code; they get one each here, by the ``limit`` they name. ``Retry-After`` stands on an answer about our own
fault only where the time is known.
"""

from __future__ import annotations

import functools
import json
import logging
import uuid
from decimal import Decimal

from django.http import HttpResponse

logger = logging.getLogger("scitex")

SERVER, CALLER = "server", "caller"
#: Refusals with a 4xx status whose reason is on our side.
OUR_REFUSALS = frozenset({"host.free_budget_exhausted"})
#: Our own faults whose Retry-After is a known time, not a guess.
KNOWN_WAIT = frozenset({"host.free_budget_exhausted"})
MESSAGE = "This was not done because of a fault on our side. Nothing was charged."
#: When the price could not be given back: no promise; ``charged`` is null.
CHECKING = "This was a fault on our side. We are checking whether anything was charged."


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


def with_fault(problem: dict, usd=0) -> dict:
    """*problem* with the fields above (a leaf's own ``retryable`` is kept).

    ``usd`` is what the caller paid; a fault on our side is never paid.
    """
    from apps.infra.spend_app.credits import charged

    fault = fault_of(problem)
    out = {**problem, "fault": fault, "retryable": bool(problem.get("retryable"))}
    if fault == SERVER:
        return {**out, **charged.told(0), "message": MESSAGE}
    return {**out, **charged.told(usd)}


def _two_causes(error: dict) -> dict:
    """A compile over a limit: our time or its size, each with its own code."""
    if error["code"] != "writer.limits_exceeded":
        return error
    size = str(error.get("limit") or "").startswith("max_")
    code = "writer.document_too_large" if size else "writer.time_limit_reached"
    kind = str(error.get("type") or "").rsplit("/", 1)[0]
    return {**error, "code": code, **({"type": f"{kind}/{code}"} if kind else {})}


def _job_error(holder: dict) -> dict:
    """*holder* (a job, or its result) with the fields on its ``error``."""
    error = holder.get("error")
    if not is_problem(error):
        return holder
    from apps.infra.spend_app.credits import give_back

    job_id = holder.get("job_id") or holder.get("id")
    if fault_of(error) == SERVER:
        # Before the answer says that nothing was charged.
        give_back.settle_compile(job_id)
    usd = give_back.price_of_compile(job_id)
    return {**holder, "error": with_fault(_two_causes(error), usd)}


def _compute_job(job: dict) -> dict:
    """A finished compute job with what it cost and what ended it."""
    from apps.workspace.console_app.services import light_jobs

    if job.get("state") not in ("succeeded", "failed", "canceled"):
        return job
    said = light_jobs.outcome(job.get("id"))
    if "error" in said:
        usd = Decimal(said.get("charged_usd", "0"))
        said["error"] = with_fault(said["error"], usd)
    return {**job, **said}


def finished(body, package: str | None = ""):
    """The JSON *body* of an answer of an operation of ``package``, as it goes out.

    ``None``: the address is no operation, so no call was booked.
    """
    if is_problem(body) and package is None:
        return with_fault(body)
    if is_problem(body):
        from apps.infra.spend_app.credits import charged

        return with_fault(body, charged.for_call(body.get("request_id")))
    if isinstance(body, dict):
        about = _compute_job if package == "compute" else _job_error
        for name in ("job", "data"):
            value = body.get(name)
            if isinstance(value, dict):
                body = {**body, name: about(value)}
            elif isinstance(value, list) and package == "compute":
                body = {**body, name: [about(job) for job in value]}
    return body


def _crashed(request, answered=None, settle=None) -> HttpResponse:
    """The problem for an exception nothing else answered (never a page).

    ``answered``: the operation's own response, when only the Hub's part after it
    failed. The call was booked by then, so its price is given back first.
    *settle* does that (``give_back.settle_call``); tests give their own.
    """
    from scitex_sdk.app.api_exec import problem_from

    from apps.infra.spend_app.credits import give_back

    request_id = (answered or {}).get("X-Request-Id") or uuid.uuid4().hex
    logger.exception("%s %s failed (%s)", request.method, request.path, request_id)
    problem = problem_from(RuntimeError())
    body = with_fault(problem.body(request_id))
    try:
        (settle or give_back.settle_call)(request_id)
    except Exception:  # noqa: BLE001 - then the answer must not speak of the price
        logger.exception(
            "GIVE BACK BY HAND: booking api:%s:call could not be given back",
            request_id,
        )
        body = {**body, "charged": None, "message": CHECKING}
    response = HttpResponse(
        json.dumps(body),
        status=problem.status,
        content_type="application/problem+json",
    )
    response["X-Request-Id"] = request_id
    return response


def told(view, package: str | None = "", *, settle=None):
    """*view* of an operation, its answers in the form above."""

    @functools.wraps(view)
    def answer(request, *args, **kwargs):
        response = None
        try:
            response = view(request, *args, **kwargs)
            if "json" not in response.get("Content-Type", "") or not response.content:
                return response
            before = json.loads(response.content)
            body = finished(before, package)
        except Exception:  # noqa: BLE001 - a caller gets a problem, never a page
            return _crashed(request, response, settle)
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
    route = str(pattern.pattern)
    package = None
    if route.startswith("api/v1/"):  # not the catch-all for unknown addresses
        package = route.removeprefix("api/v1/").partition("/")[0]
    pattern.callback = told(pattern.callback, package)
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
