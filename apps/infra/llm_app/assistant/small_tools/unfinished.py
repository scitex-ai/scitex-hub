"""How a question ends: with the steps' own answers, whatever the AI did.

* The steps' answers are the reply: when everything asked for is done, the AI
  is not asked again, which saves a round of the limit and an invented sentence.
* When the AI answered with words, with nothing, or not at all, the steps the
  message asks for are run all the same (:func:`.setup.rescue`).
* After a failure the person reads what was done before it: the files made or
  changed, and one next step.
"""

from __future__ import annotations

from django.utils import translation
from django.utils.translation import gettext as _

from .setup import rescue
from .words import plain

#: Files named after a failure; the others are counted.
MAX_NAMED = 8
#: How long an AI at its limit is waited for when the step can run without it.
PATIENCE_SECONDS = 20.0


def _turn(ctx):
    return getattr(ctx, "small", None)


def notes_of(ctx) -> list[str]:
    turn = _turn(ctx)
    return [turn.note] if turn is not None and turn.note else []


def answer(ctx) -> str | None:
    """The answer the steps gave, or None when none ran."""
    turn = _turn(ctx)
    return turn.text() if turn is not None and turn.said else None


def over(ctx) -> bool:
    turn = _turn(ctx)
    return turn is not None and turn.finished()


def may_go_on(ctx, actions) -> bool:
    """Whether a step is asked for that needs no answer of the AI."""
    return rescue(ctx, actions) is not None


async def steps(ctx, actions, run, gate, language):
    """Run the steps still asked for, as events. *run* is the turn's own runner."""
    from ..step_events import _start_event, _step_events
    from ..step_titles import shown_title

    while (found := rescue(ctx, actions)) is not None:
        action, arguments = found
        before = len(_turn(ctx).done)
        label = shown_title(action, language)
        yield _start_event(label, action)
        async for event in run(action, arguments=arguments):
            if not isinstance(event, tuple):
                yield event
                continue
            result, status, elapsed = event
        gate.saw(action, result, status)
        for event in _step_events(label, result, status, elapsed, action, ctx):
            yield event
        if len(_turn(ctx).done) == before or not result.ok:
            return  # a step that did not end is not tried twice


def after_failure(ctx, gate, sentence: str, language) -> str | None:
    """What the person reads when the AI service failed after something was done.

    None: nothing was done, and the failure itself is the answer.
    """
    turn, own = _turn(ctx), answer(ctx)
    if own is not None and turn.finished():
        return own
    with translation.override(language or translation.get_language()):
        parts = [own] if own else []
        if not own:
            files = _files(gate.changes)
            if not files:
                return None
            parts.append(_("This was done before the AI service stopped:"))
            parts.append(files)
        parts.append(
            f"{sentence} " + _("What was done stays; nothing else was changed.")
        )
    return "\n\n".join(parts)


def _files(changes) -> str:
    said = {
        "create": _("- made: %(path)s"),
        "delete": _("- deleted: %(path)s"),
    }
    shown = [c for c in changes if "_out/" not in c.path and not c.path.startswith(".")]
    lines = [
        said.get(c.event, _("- changed: %(path)s")) % {"path": plain(c.path)}
        for c in shown[:MAX_NAMED]
    ]
    left = len(shown) - len(lines)
    if left > 0:
        lines.append(_("- and %(count)d more files") % {"count": left})
    return "\n".join(lines)


# EOF
