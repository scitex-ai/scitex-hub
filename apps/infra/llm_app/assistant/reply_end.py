"""A reply that ended before the model was done: noticed, said, counted.

A provider says why it stopped: ``finish_reason: "length"`` (OpenAI, vLLM, Groq,
and LiteLLM for every provider) or ``stop_reason: "max_tokens"`` (Anthropic).
Until 2026-12-23 nothing here read it, and such an answer looked finished or, when
the model had only been thinking, was empty.

There are three reasons (:func:`why_cut`), and the person is told which:

* :data:`LIMIT` - the answer used all its output tokens;
* :data:`CONTEXT` - the conversation left the model no room. vLLM does not refuse
  such a request: it answers with what is left and ends with ``length`` (130,846
  tokens of request, limit 8192: 226 came). A shorter question does not help;
* :data:`TIME` - the turn's own time was over.

The sentence (:func:`cut_off_event`) stands under the answer, never in it: the pane
saves it as a ``note``, which is no history for the model. No tool call of such an
answer runs (call_arguments.py). One log line names the model, the limit, the
reason and whether anything could be read (:func:`log_cut_off`); no text of the
question or the answer.
"""

from __future__ import annotations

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

#: Why a reply ended early.
LIMIT, CONTEXT, TIME = "limit", "context", "time"
#: A reply that has clearly fewer tokens than it was allowed had no more room.
#: A little less than the limit may be a matter of counting.
NEAR_THE_LIMIT = 0.9

#: The start of a part some servers leave in the text when the model is stopped
#: inside it (vLLM's tool and reasoning parsers need the closing mark).
_OPEN_CALL = re.compile(r"<tool_call>(?!.*</tool_call>).*\Z", re.DOTALL)
_OPEN_THINKING = re.compile(r"\A\s*<think>(?!.*</think>).*\Z", re.DOTALL)
_CALL_NAME = re.compile(r'"name"\s*:\s*"([\w.-]+)"|<function=([\w.-]+)>')


def cut_off(reason: object) -> bool:
    """Whether a provider's finish reason says the reply reached its limit."""
    return isinstance(reason, str) and reason in LIMIT_REASONS


def why_cut(reason: str, usage: object, limit: int, window: int = 0) -> str:
    """:data:`CONTEXT` or :data:`LIMIT`, by the provider's own count.

    *window* is the model's context in tokens (0: not known). Without a count it
    is the limit.
    """
    if reason == "model_context_window_exceeded":
        return CONTEXT
    counts = usage if isinstance(usage, dict) else {}
    asked, came = counts.get("prompt_tokens"), counts.get("completion_tokens")
    if not isinstance(asked, int) or not isinstance(came, int):
        return LIMIT
    if window > 0 and asked + came >= window:
        return CONTEXT
    return CONTEXT if came < limit * NEAR_THE_LIMIT else LIMIT


def split_text(text: str) -> tuple[str, bool, dict | None]:
    """What can be read of a cut-off *text*, whether it broke off in a tool call,
    and that call when its name had been written."""
    text = _OPEN_THINKING.sub("", text or "")
    found = _OPEN_CALL.search(text)
    if found is None:
        return text, False, None
    named = _CALL_NAME.search(found.group())
    name = next((n for n in named.groups() if n), "") if named else ""
    function = {"name": name, "arguments": ""}
    call = {"id": "cut-off", "type": "function", "function": function}
    return text[: found.start()].rstrip(), True, call if name else None


def log_cut_off(
    model: str, limit, *, visible: bool, tool_call: bool = False, why: str = LIMIT
) -> None:
    """Counted without content: which model, which limit, was anything readable."""
    logger.warning(
        "answer ended at the output limit: model=%s limit=%s visible=%s "
        "tool_call=%s why=%s",
        model,
        limit,
        "yes" if visible else "no",
        "yes" if tool_call else "no",
        why,
    )


def cut_off_event(
    language: str | None = None, *, visible: bool, why: str = LIMIT
) -> dict:
    """The stream's ``cut_off`` event; with text on the screen that can go on, also
    the words of the button that asks for the rest."""
    with translation.override(language or translation.get_language()):
        event = {"type": CUT_OFF, "visible": visible}
        if why == CONTEXT:
            # Not "continue": that would make the conversation longer still.
            return {
                **event,
                "text": _(
                    "The conversation has become longer than this AI can read. "
                    "Please start a new conversation."
                ),
            }
        if why == TIME:
            stopped = _("The answer took too long and was stopped midway.")
            again = _("The AI may be busy. Please wait a little and try again.")
        else:
            stopped = _("The answer became too long and stopped midway.")
            # The question need not be long: the model may only have thought.
            again = _("Please try again, or ask for one thing at a time.")
            if not visible:
                stopped = _(
                    "The AI used up the length of one answer before it wrote anything."
                )
        # Japanese sentences follow each other without a space.
        space = "" if stopped.endswith("。") else " "
        if not visible:
            return {**event, "text": f"{stopped}{space}{again}"}
        offer = _('Send "Continue" and the AI writes the rest.')
        return {
            **event,
            "text": f"{stopped}{space}{offer}",
            "continue_label": pgettext("the rest of a cut-off answer", "Continue"),
            "continue_prompt": _(
                "Continue your last answer from exactly where it stopped, "
                "without repeating it."
            ),
        }


def nothing_to_read(
    changed: bool, notes: list, language: str | None, why: str = LIMIT
) -> list[dict]:
    """The end of a turn that was cut off before a word could be read; what its
    steps *changed* is said, since asking again would do it again."""
    from .reply_check import empty_reply_line
    from .user_notes import followed_by

    done = empty_reply_line(language, changed=True) if changed else ""
    text = followed_by(done, notes)
    return [
        *([{"type": "chunk", "text": text}] if text else []),
        cut_off_event(language, visible=False, why=why),
        {"type": "done"},
    ]


def call_not_run(error: str, cut: bool, language: str | None):
    """The result of a call that may not run (call_arguments.py): nothing ran."""
    from .actions import ActionResult

    note = {"note": cut_call_line(language)} if cut else {}
    return ActionResult({"ok": False, "error": error, **note})


def cut_call_line(language: str | None = None) -> str:
    """On the step's tag: why this call did not run."""
    with translation.override(language or translation.get_language()):
        return _("not run (the AI's answer was cut off)")


# EOF
