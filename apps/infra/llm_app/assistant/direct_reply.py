"""The number check of the chats that do not run through turn.py.

A user with their own AI key (``services/llm_service.py``) and the
SciTeX-funded chat (``views/chat.py``) get the model's reply as it is. The
checks are those of the managed assistant (number_check.py); only what follows
differs: these chats send no request twice, and one more would be paid by the
user or taken from their allowance. So the model is not asked again:

* values that look read from a source and stand nowhere: the reply is replaced;
* single numbers without a source: a line under the reply names them.

These chats write no step log (``models.AssistantStep``); what was done is
logged under the step log's names.
"""

from __future__ import annotations

import json
import logging

from .finish_gate import unsourced_line
from .number_check import INVENTED_DATA, UNSOURCED_NUMBERS, NumberSources
from .reply_check import invented_data_line, is_japanese

logger = logging.getLogger(__name__)


class DirectReply:
    """One answer of such a chat; made before the model is asked."""

    def __init__(self, messages: list[dict], user):
        self.sources = NumberSources(messages)
        self.user = user
        #: The tool loops append the calls and their results to this list.
        self.messages = messages
        self.asked = len(messages)

    def correction(
        self, text: str, *, project_tools=None, name_missing: bool = True
    ) -> dict | None:
        """The event that corrects the reply *text*, or None when it may stay.

        ``replace`` takes the whole reply back, ``chunk`` adds a line under it.
        *project_tools* are the ones of the turn that could read a source.
        """
        if project_tools is not None:
            self._add_results(project_tools)
        if self.sources.invented(text):
            self._log(INVENTED_DATA, "replaced")
            line = invented_data_line(None, can_read=project_tools is not None)
            return {"type": "replace", "text": line}
        missing = self.sources.missing(text) if name_missing else []
        if not missing:
            return None
        self._log(UNSOURCED_NUMBERS, "unmet")
        line = unsourced_line(missing, japanese=is_japanese(self.sources.question))
        return {"type": "chunk", "text": f"\n\n{line}"}

    def _add_results(self, project_tools) -> None:
        """What the project's tools returned. The browser's own tools (speech,
        page actions) return nothing that is data."""
        names = {}
        for message in self.messages[self.asked :]:
            for call in message.get("tool_calls") or []:
                names[call["id"]] = call["function"]["name"]
            name = names.get(message.get("tool_call_id"))
            if name in project_tools.entries:
                text, read = _result(message["content"])
                changes = not project_tools.only_reads(name)
                self.sources.add(text, changes=changes, read=read)

    def _log(self, name: str, status: str) -> None:
        logger.info(
            "assistant step user=%s kind=check name=%s status=%s",
            self.user.pk,
            name,
            status,
        )


def _result(text: str) -> tuple[str, bool]:
    """A tool's result as readable text, and whether the tool succeeded."""
    try:
        data = json.loads(text)
    except ValueError:
        return text, not text.startswith("Error")  # the tool loops' own words
    # An API escapes Japanese letters; the digits of an escape are no numbers.
    readable = json.dumps(data, ensure_ascii=False)
    # {"error": ...}, or the API's problem document (RFC 9457).
    failed = isinstance(data, dict) and (
        bool(data.get("error")) or {"type", "code", "request_id"} <= data.keys()
    )
    return readable, not failed


def corrected(text: str, event: dict | None) -> str:
    """The reply *text* after :meth:`DirectReply.correction`, for a reply sent whole."""
    if event is None:
        return text
    return event["text"] if event["type"] == "replace" else text + event["text"]


# EOF
