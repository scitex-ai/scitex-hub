"""A round of a model of our own, put together from its stream.

With 30 people at once our own server writes 13 to 17 tokens a second for one of
them (measured 2026-12-23), so 8192 tokens may take ten minutes. A reply that is
not streamed shows nothing until all of it is written, and a timeout cannot tell a
slow answer from a dead server. Streamed, the timeout guards the silence between
two pieces, a turn that nobody listens to any more stops the server's work, and
what came before the turn's time was over can still be shown.
"""

from __future__ import annotations

import json


class RoundStream:
    """What has come of one round so far; read by another thread at any time."""

    def __init__(self):
        #: The turn's time was over before the round was (turn_rounds.py).
        self.out_of_time = False
        self.start_again()

    def start_again(self) -> None:
        """Forget what came: the round broke off and is asked for once more."""
        self.reason: str | None = None
        self._text: list[str] = []
        self._calls: dict[int, dict] = {}
        self._usage: dict | None = None

    def has_begun(self) -> bool:
        """Whether any text or call has come."""
        return bool(self._text or self._calls)

    def read(self, data: bytes) -> None:
        """One ``data:`` line of the stream; ValueError when it says it failed."""
        body = json.loads(data)
        if body.get("error"):
            raise ValueError("the server ended the stream with an error")
        self._usage = body.get("usage") or self._usage
        choices = body.get("choices") or []
        if not choices:
            return
        self.reason = choices[0].get("finish_reason") or self.reason
        delta = choices[0].get("delta") or {}
        if delta.get("content"):
            self._text.append(delta["content"])
        for piece in delta.get("tool_calls") or []:
            self._add(piece)

    def _add(self, piece: dict) -> None:
        call = self._calls.setdefault(
            piece.get("index") or 0,
            {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
        )
        call["id"] = piece.get("id") or call["id"]
        written = piece.get("function") or {}
        call["function"]["name"] = written.get("name") or call["function"]["name"]
        call["function"]["arguments"] += written.get("arguments") or ""

    def message(self) -> dict:
        """The assistant message as far as it came."""
        text = "".join(list(self._text))
        message = {"role": "assistant", "content": text or None}
        if calls := list(self._calls.values()):
            message["tool_calls"] = calls
        return message

    def body(self) -> dict:
        """The same as an answer that was not streamed."""
        choice = {"message": self.message(), "finish_reason": self.reason}
        return {"choices": [choice], "usage": self._usage}


# EOF
