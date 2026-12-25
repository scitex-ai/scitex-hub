"""``hub/events``: the caller's event log over /api/v1/hub/events (rows #34-#35).

A CLI, an HPC job or a CI run reports an asynchronous result, and a program
reads its own results back:

* ``POST /api/v1/hub/events``             record an event (201 + Location)
* ``GET  /api/v1/hub/events``             the caller's events, newest first,
  filtered by the declared ``type``, ``project`` and ``status`` parameters
* ``GET  /api/v1/hub/events/{event_id}``  one of the caller's events

These replace the legacy ``POST /api/events/`` and ``GET /api/events/list/``
(``integrations_app.views_events``), which keep answering with
``Deprecation`` and a ``Link`` to this resource. The record is the same
``integrations_app.Event`` row, so both surfaces see the same log.

``id`` is the row id as a string. Another user's event is the same 404 as an
absent one (API-E004).
"""

from __future__ import annotations

from scitex_sdk.app.api_exec import ApiPage, ApiProblem
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiField

from apps.infra.integrations_app.models import Event

from ._common import not_found, rfc3339, user_of

_H = __name__

#: Field -> (default, model max_length) for the free-text event columns.
_TEXT_FIELDS = {
    "type": ("", Event._meta.get_field("type").max_length),
    "project": ("", Event._meta.get_field("project").max_length),
    "status": ("unknown", Event._meta.get_field("status").max_length),
    "source": ("local", Event._meta.get_field("source").max_length),
}

OPERATIONS = (
    ApiOperation(
        "hub",
        "events",
        "list",
        f"{_H}:list_events",
        summary="The caller's events, newest first",
        params=(
            ApiField("type", "string", False, "Only events of this type"),
            ApiField("project", "string", False, "Only events of this project"),
            ApiField("status", "string", False, "Only events with this status"),
        ),
        paginated=True,
        default_limit=50,
        max_limit=200,
    ),
    ApiOperation(
        "hub", "events", "get", f"{_H}:get_event", summary="One of the caller's events"
    ),
    ApiOperation(
        "hub",
        "events",
        "create",
        f"{_H}:create_event",
        summary="Record an event from a CLI, HPC job or CI run",
        params=(
            ApiField("type", "string", True, "Event type, e.g. test_complete"),
            ApiField("project", "string", False, "Project name"),
            ApiField("status", "string", False, "Outcome; default 'unknown'"),
            ApiField("payload", "object", False, "Event-specific data; default {}"),
            ApiField("source", "string", False, "Origin; default 'local'"),
        ),
    ),
)


def serialize(event: Event) -> dict:
    return {
        "id": str(event.pk),
        "type": event.type,
        "project": event.project,
        "status": event.status,
        "payload": event.payload,
        "source": event.source,
        "created_at": rfc3339(event.created_at),
    }


def _text(call, name: str) -> str:
    default, max_length = _TEXT_FIELDS[name]
    value = call.params.get(name)
    value = default if value is None else value.strip()
    if len(value) > max_length:
        raise ApiProblem(
            400,
            "api.invalid_parameter",
            f"{name} is longer than {max_length} characters",
            errors=[{"field": name, "code": "too_long", "message": str(max_length)}],
        )
    return value


def list_events(call) -> ApiPage:
    rows = Event.objects.filter(user=user_of(call))
    for name in ("type", "project", "status"):
        if call.params.get(name):
            rows = rows.filter(**{name: call.params[name]})
    rows = rows.order_by("-created_at", "-pk")
    total = rows.count()
    page = list(rows[call.offset : call.offset + call.limit])
    return ApiPage(
        [serialize(e) for e in page],
        has_more=call.offset + len(page) < total,
        total=total,
    )


def get_event(call) -> dict:
    event = None
    if str(call.id).isdigit() and len(str(call.id)) <= 18:
        event = Event.objects.filter(user=user_of(call), pk=int(call.id)).first()
    if event is None:
        raise not_found()
    return serialize(event)


def create_event(call) -> dict:
    fields = {name: _text(call, name) for name in _TEXT_FIELDS}
    if not fields["type"]:
        raise ApiProblem(400, "api.invalid_parameter", "type must not be blank")
    payload = call.params.get("payload")
    event = Event.objects.create(
        user=user_of(call), payload={} if payload is None else payload, **fields
    )
    return serialize(event)
