"""A reply that ended at the output limit: noticed, said to the person, counted.

A provider says why it stopped: ``finish_reason: "length"`` (OpenAI, vLLM, Groq,
and LiteLLM for every provider) or ``stop_reason: "max_tokens"`` (Anthropic).
Until 2026-12-23 nothing here read it, and such an answer looked finished or, when
the model had only been thinking, was empty.

* The person gets a sentence of the pane's own under the answer
  (:func:`cut_off_event`), never a part of the answer: the pane saves it as a
  ``note``, which is no history for the model.
* A tool call the model was still writing does not run (:func:`whole_arguments`).
* One log line names the model, the limit and whether anything could be read
  (:func:`log_cut_off`); no text of the question or the answer.
"""

from __future__ import annotations

import json
import logging
import re

from django.utils import translation
from django.utils.translation import gettext as _
from django.utils.translation import pgettext

logger = logging.getLogger(__name__)

#: The stream event's type.
CUT_OFF = "cut_off"
#: What providers call it. The last is Anthropic's word for a full context.
LIMIT_REASONS = frozenset({"length", "max_tokens", "model_context_window_exceeded"})

#: What the model reads for a tool call it could not finish.
CUT_CALL_ERROR = (
    "Not run: you were cut off while writing this call, so its arguments are "
    "incomplete. Call the tool again with shorter arguments, or in smaller parts."
)

#: The start of a part some servers leave in the text when the model is stopped
#: inside it (vLLM's tool and reasoning parsers need the closing mark).
_OPEN_CALL = re.compile(r"<tool_call>(?!.*</tool_call>).*\Z", re.DOTALL)
_OPEN_THINKING = re.compile(r"\A\s*<think>(?!.*</think>).*\Z", re.DOTALL)
_CALL_NAME = re.compile(r'"name"\s*:\s*"([\w.-]+)"|<function=([\w.-]+)>')


def cut_off(reason: object) -> bool:
    """Whether a provider's finish reason says the reply reached its limit."""
    return isinstance(reason, str) and reason in LIMIT_REASONS


def whole_arguments(raw: object, *, cut: bool = False) -> dict | None:
    """The arguments of a tool call, or None when they are not a whole object.

    None at all means "no arguments", except where the model was *cut* off: then
    it had not written them yet.
    """
    if isinstance(raw, dict):
        return raw
    if not raw:
        return None if cut else {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def split_text(text: str) -> tuple[str, dict | None]:
    """What can be read of a cut-off *text*, and the tool call it broke off in."""
    text = _OPEN_THINKING.sub("", text or "")
    found = _OPEN_CALL.search(text)
    if found is None:
        return text, None
    named = _CALL_NAME.search(found.group())
    name = next((n for n in named.groups() if n), "") if named else ""
    function = {"name": name, "arguments": ""}
    call = {"id": "cut-off", "type": "function", "function": function}
    return text[: found.start()].rstrip(), call if name else None


def without_cut_arguments(calls: list[dict], *, cut: bool) -> list[dict]:
    """*calls* as they go back to the provider: several refuse a request whose
    earlier arguments are not JSON."""
    kept = []
    for call in calls:
        function = call.get("function") or {}
        if whole_arguments(function.get("arguments"), cut=cut) is None:
            call = {**call, "function": {**function, "arguments": "{}"}}
        kept.append(call)
    return kept


def log_cut_off(model: str, limit, *, visible: bool, tool_call: bool = False) -> None:
    """Counted without content: which model, which limit, was anything readable."""
    logger.warning(
        "answer ended at the output limit: model=%s limit=%s visible=%s tool_call=%s",
        model,
        limit,
        "yes" if visible else "no",
        "yes" if tool_call else "no",
    )


def cut_off_event(language: str | None = None, *, visible: bool) -> dict:
    """The stream's ``cut_off`` event; with text on the screen, also the words of
    the button that asks for the rest."""
    with translation.override(language or translation.get_language()):
        if not visible:
            text = _(
                "The answer became too long and stopped midway. Please split your "
                "question into shorter ones and try again."
            )
            return {"type": CUT_OFF, "visible": False, "text": text}
        stopped = _("The answer became too long and stopped midway.")
        offer = _('Send "Continue" and the AI writes the rest.')
        return {
            "type": CUT_OFF,
            "visible": True,
            # Japanese sentences follow each other without a space.
            "text": f"{stopped}{'' if stopped.endswith('。') else ' '}{offer}",
            "continue_label": pgettext("the rest of a cut-off answer", "Continue"),
            "continue_prompt": _(
                "Continue your last answer from exactly where it stopped, "
                "without repeating it."
            ),
        }


def nothing_to_read(changed: bool, notes: list, language: str | None) -> list[dict]:
    """The end of a turn that was cut off before a word could be read; what its
    steps *changed* is said, since asking again would do it again."""
    from .reply_check import empty_reply_line
    from .user_notes import followed_by

    done = empty_reply_line(language, changed=True) if changed else ""
    text = followed_by(done, notes)
    return [
        *([{"type": "chunk", "text": text}] if text else []),
        cut_off_event(language, visible=False),
        {"type": "done"},
    ]


def incomplete_call(cut: bool, language: str | None):
    """The result of a call whose arguments are not whole: nothing ran."""
    from .actions import ActionResult

    if not cut:
        return ActionResult({"ok": False, "error": "Arguments must be an object."})
    note = cut_call_line(language)
    return ActionResult({"ok": False, "error": CUT_CALL_ERROR, "note": note})


def cut_call_line(language: str | None = None) -> str:
    """On the step's tag: why this call did not run."""
    with translation.override(language or translation.get_language()):
        return _("not run (the AI was cut off while writing it)")


# EOF
