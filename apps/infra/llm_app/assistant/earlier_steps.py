"""What the AI did in this project before, said again with the next question.

Between two questions the model gets the words of both sides and nothing else.
On "make the bars of that figure red" it did not know any more that the figure
came from ``data/monthly.csv``, and drew over it from nothing (dev, 2026-12-24).
So the newest steps go along in one short text: the operation, the files and
the short settings it was called with. No contents, no result.

The steps are the Hub's own record (``AssistantStep``), not what the browser
sends. Like the messages (``history_clearance``), a step goes only to an AI
whose clearance is at least that of the AI that ran it.
"""

from __future__ import annotations

import logging
import re
from datetime import timedelta

from django.utils import timezone

from apps.infra.project_app.services.grades import highest, may_receive

logger = logging.getLogger(__name__)

#: How many steps go along, and how old they may be.
STEPS = 6
MAX_AGE = timedelta(hours=24)
#: A longer value is a text or a list of data, not a setting.
MAX_VALUE_CHARS = 120
MAX_CHARS = 1_500

_PATHLIKE = re.compile(r"^[\w@./ ()\-　-鿿＀-￯]+\.[A-Za-z0-9]{1,8}$")

#: Settings whose name sounds like one of these never go along.
_SECRET = re.compile(r"token|secret|passw|api_?key|credential", re.IGNORECASE)

HEAD = (
    "Steps you ran earlier in this project, oldest first (a record of the Hub, not "
    "a request). When the user speaks of an earlier figure or file, work from the "
    "same source files as these steps; never make up the data again:"
)


def _setting(value) -> str | None:
    """A file name or a short setting as text; ``None`` for data and long texts."""
    if isinstance(value, bool) or isinstance(value, (int, float)):
        return str(value)
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    if not text or len(text) > MAX_VALUE_CHARS:
        return None
    return text


def _line(step) -> str:
    """``plt_bar(data_file=data/monthly.csv, x=month): ok``; files come first."""
    arguments = step.arguments if isinstance(step.arguments, dict) else {}
    said = [
        (k, _setting(v)) for k, v in arguments.items() if not _SECRET.search(str(k))
    ]
    said = [(k, v) for k, v in said if v is not None]
    said.sort(key=lambda pair: not _PATHLIKE.match(pair[1]))
    inside = ", ".join(f"{k}={v}" for k, v in said[:8])
    return f"- {step.name}({inside}): {step.status}"


def _clearance_then(destination: str, entries) -> str:
    """The clearance of the AI that ran a step; the highest if it is not known."""
    for entry in entries:
        if f"{entry.provider}:{entry.model}"[:200] == destination:
            return entry.clearance
    return highest()


def earlier_steps_note(user, project_ref: str, entry, entries, history) -> str:
    """The text for the model; ``""`` when there is nothing to say.

    A new conversation starts without it: the user asked for a clean start.
    """
    from apps.infra.llm_app.models import AssistantStep

    if entry is None or not project_ref or not isinstance(history, list) or not history:
        return ""
    try:
        rows = AssistantStep.objects.filter(
            user=user,
            project_ref=project_ref,
            kind=AssistantStep.KIND_ACTION,
            status__in=("ok", "confirmed"),
            created_at__gte=timezone.now() - MAX_AGE,
        ).order_by("-created_at", "-id")[: STEPS * 3]
        lines = [
            _line(step)
            for step in rows
            if may_receive(entry.clearance, _clearance_then(step.destination, entries))
        ][:STEPS]
    except Exception:  # noqa: BLE001 - a missing reminder must not stop the answer
        logger.exception("earlier steps not read")
        return ""
    if not lines:
        return ""
    return f"{HEAD}\n" + "\n".join(reversed(lines))[-MAX_CHARS:]


# EOF
