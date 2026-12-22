"""The server's own record of a turn, for destinations that require one.

An entry with ``"record_turns": true`` gets one ``models.AssistantTurnRecord``
per turn: who, which model and project, every request's messages, every reply,
every tool call with its whole result, how the turn ended and when. The
browser takes no part in it and the user cannot delete it; it goes when its
retention period is over (``llm_app.turn_retention``).

* :func:`recorded_turn` wraps the turn. The row is committed before anything
  else happens; if it cannot be, the turn is refused and nothing is sent.
* :func:`sending` puts a request on record before it leaves. A record that
  cannot be written ends the turn there; ``transport`` refuses on its own a
  request that did not come through here.
* A closed browser marks the turn ``interrupted``. A reply or a tool result
  that arrives after that is still added.

What is stored is what was sent, except for ``record_cleaning``: secrets are
masked (``masked`` says so; length and place stay) and an image is kept once, apart from the messages.
Earlier messages of the conversation are references to the turns that hold
them (``record_history``).
For any other entry every function here does nothing.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from dataclasses import replace

from asgiref.sync import sync_to_async
from django.db import transaction
from django.utils import timezone, translation

from .approval import valid_approval
from .errors import error_event
from .record_cleaning import RecordCleaner
from .record_history import earlier_messages, remember
from .transport import TransportError

logger = logging.getLogger(__name__)

#: A streamed reply is saved at least this often while it arrives, so a killed
#: server process loses at most that much of it.
STREAM_SAVE_SECONDS = 2.0


def _log_failure(what: str, exc: Exception) -> None:
    """The type only: a database error may quote what the user entered."""
    logger.error("assistant %s: %s", what, type(exc).__name__)


class RecordUnavailable(TransportError):
    """The turn's record could not be written, so the turn must stop."""

    def __init__(self):
        super().__init__("The turn could not be recorded.", category="not_recorded")


class TurnRecorder:
    """Writes one turn's record; used from the event loop's worker threads."""

    def __init__(self, row, cleaner: RecordCleaner):
        self._row, self._cleaner = row, cleaner
        self._lock = threading.RLock()
        self._broken = False
        self._saved_at = time.monotonic()
        #: A request is on record and may leave (``transport`` asks this).
        self.round_open = False
        self.finished = False
        #: How the messages before the turn's own question are stored.
        self._earlier: dict[int, dict] | None = None
        self._reply_kept = False

    @property
    def turn_id(self) -> str:
        return self._row.turn_id.hex

    @classmethod
    def open(
        cls, user, entry, prompt: str, project_ref: str, shown_prompt: str = ""
    ) -> TurnRecorder:
        """The committed ``started`` row, before anything is sent.

        ``shown_prompt``: the prompt as the pane shows it, when it differs
        (attached files); later turns send that form.
        """
        from apps.infra.llm_app.models import AssistantTurnRecord

        approved = {}
        approval = valid_approval(user, entry.id)
        if approval is None and not entry.approved_for(user):
            raise RecordUnavailable()  # revoked since the request was admitted
        if approval is not None:
            approved = {
                "approved_by_id": approval.reviewed_by_id,
                "approved_by": approval.reviewed_by_username,
                "approved_at": approval.reviewed_at,
            }
        cleaner = RecordCleaner()
        text = cleaner.text(prompt)
        row = AssistantTurnRecord(
            turn_id=uuid.UUID(entry.turn_id) if entry.turn_id else uuid.uuid4(),
            user_id=user.pk,
            username=user.get_username(),
            destination_id=entry.id,
            destination_label=entry.label,
            provider=entry.provider,
            model=entry.model,
            api_base=entry.api_base,
            project_ref=project_ref,
            prompt=text,
            masked=cleaner.masked,
            **approved,
        )
        with transaction.atomic():
            row.save()
            remember(row, cleaner, prompt, shown_prompt)
        return cls(row, cleaner)

    def _save(self, *names: str) -> None:
        """Write *names*; a failure is final (nothing more may be sent)."""
        self._row.images = self._cleaner.images
        self._row.masked = self._cleaner.masked
        fields = {n: getattr(self._row, n) for n in (*names, "images", "masked")}
        try:
            changed = type(self._row).objects.filter(pk=self._row.pk).update(**fields)
        except Exception as exc:  # noqa: BLE001 - any failure stops the turn
            self._broken = True
            _log_failure(f"turn {self.turn_id} not recorded", exc)
            raise RecordUnavailable() from exc
        if changed != 1:
            self._broken = True
            logger.error("assistant turn %s: its record is gone", self.turn_id)
            raise RecordUnavailable()
        self._saved_at = time.monotonic()

    def sending(self, messages: list, tools: list | None, streamed: bool) -> dict:
        with self._lock:
            self.round_open = False
            if self._broken:
                raise RecordUnavailable()
            stored = self._cleaner.clean(messages)
            for position, message in self._earlier_messages(messages).items():
                stored[position] = message
            sent = {
                "started_at": timezone.now().isoformat(),
                "messages": stored,
                "tools": [t["function"]["name"] for t in tools or []],
                "streamed": streamed,
            }
            self._row.rounds.append(sent)
            self._save("rounds")
            self.round_open = True
            return sent

    def _earlier_messages(self, messages: list) -> dict[int, dict]:
        """The same in every round of the turn: found once, before the first."""
        if self._earlier is None:
            try:
                with transaction.atomic():
                    self._earlier = earlier_messages(self._row, self._cleaner, messages)
            except Exception as exc:  # noqa: BLE001 - not recorded, not sent
                self._broken = True
                _log_failure(f"turn {self.turn_id}: history not recorded", exc)
                raise RecordUnavailable() from exc
        return self._earlier

    def repeated(self, added: dict, detail: str) -> None:
        """This round's request leaves once more with *added* at its end."""
        with self._lock:
            if self._broken:
                raise RecordUnavailable()
            again = {
                "started_at": timezone.now().isoformat(),
                "added": self._cleaner.clean(added),
                "provider_message": self._cleaner.text(detail),
            }
            self._row.rounds[-1].setdefault("repeats", []).append(again)
            self._save("rounds")

    def answered(self, sent: dict, *, reply=None, error="", detail="") -> None:
        with self._lock:
            self.round_open = False
            sent["ended_at"] = timezone.now().isoformat()
            if reply is not None:
                sent["reply"] = self._cleaner.clean(reply)
            if error:
                sent["error"] = error
            if detail:
                # The provider's own words; the log has only their length.
                sent["provider_message"] = self._cleaner.text(detail)
            self._save("rounds")

    def tool(self, name: str, arguments, status: str, result=None) -> dict:
        with self._lock:
            call = {
                "started_at": timezone.now().isoformat(),
                "name": self._cleaner.text(str(name)),
                "arguments": self._cleaner.clean(arguments),
                "status": status,
            }
            if result is not None:
                call["result"] = self._cleaner.clean(result.data)
            self._row.tool_calls.append(call)
            self._save("tool_calls")
            return call

    def tool_ended(self, call: dict, status: str, result) -> None:
        """From the tool's own thread; a failure stops the next request."""
        try:
            with self._lock:
                call["ended_at"] = timezone.now().isoformat()
                call["status"] = status
                call["result"] = self._cleaner.clean(result.data)
                self._save("tool_calls")
        except Exception as exc:  # noqa: BLE001 - the tool itself did run
            self._broken = True
            _log_failure(f"turn {self.turn_id}: tool not recorded", exc)

    def shown(self, text: str) -> bool:
        """Add *text* to the reply; True when it is time to save it."""
        with self._lock:
            self._row.reply += text
            return time.monotonic() - self._saved_at >= STREAM_SAVE_SECONDS

    def save_reply(self) -> None:
        with self._lock:
            self._write_reply()

    def _write_reply(self, *names: str) -> None:
        shown = self._row.reply
        # Cleaned as a whole: a secret may be split over two chunks.
        self._row.reply = self._cleaner.text(shown)
        last = self._row.rounds[-1] if self._row.rounds else {}
        if last.get("streamed") and shown:
            # What was shown is this round's reply, word for word.
            last["reply"] = {"role": "assistant", "content": self._row.reply}
            last["ended_at"] = timezone.now().isoformat()
        try:
            self._save("reply", "rounds", *names)
        finally:
            self._row.reply = shown

    def finish(self, status: str, error: str = "") -> bool:
        """The end of the turn; False when it could not be written."""
        with self._lock:
            self.finished = True
            self._row.status = status
            self._row.error = self._cleaner.text(error)[:500]
            self._row.ended_at = timezone.now()
            try:
                self._write_reply("status", "error", "ended_at")
                if not self._reply_kept:
                    self._reply_kept = True
                    remember(self._row, self._cleaner, self._row.reply)
            except Exception as exc:  # noqa: BLE001 - the caller says so
                _log_failure(f"turn {self.turn_id}: its end not recorded", exc)
                return False
            return True


# --- called by the turn's own code; nothing without a recorder -----------------


async def sending(entry, messages: list, tools=None, *, streamed=False):
    """Put one request on record before it leaves, or raise."""
    if not entry.record_turns:
        return None
    if entry.recorder is None:
        raise RecordUnavailable()
    return await sync_to_async(entry.recorder.sending)(messages, tools, streamed)


async def received(entry, sent, message: dict) -> None:
    if sent is not None:
        await sync_to_async(entry.recorder.answered)(sent, reply=message)


async def failed(entry, sent, exc: TransportError) -> None:
    if sent is None or isinstance(exc, RecordUnavailable):
        return
    code = f"{exc.category} {exc.status or ''}".strip()
    await sync_to_async(entry.recorder.answered)(
        sent, error=code, detail=exc.detail
    )


async def tool_started(entry, name: str, arguments):
    """Record a call before it runs; returns ``(status, result)``'s writer."""
    if entry.recorder is None:
        return None
    recorder = entry.recorder
    call = await sync_to_async(recorder.tool)(name, arguments, "running")
    return lambda status, result: recorder.tool_ended(call, status, result)


async def tool_not_run(entry, name, call: dict, result, status: str) -> None:
    """Record a call the model made that the Hub did not run."""
    if entry.recorder is None:
        return
    arguments = (call.get("function") or {}).get("arguments")
    await sync_to_async(entry.recorder.tool)(name, arguments, status, result)


async def recorded_turn(request, data: dict, entry, run, make_context):
    """``run(request, data, entry)``'s events, with the turn on record."""
    language = translation.get_language()

    def start():
        from apps.infra.llm_app.views.chat_prompt import request_context

        ctx = make_context(request, request_context(data))
        return TurnRecorder.open(
            request.user,
            entry,
            str(data.get("prompt") or ""),
            ctx.project_ref,
            str(data.get("shown_prompt") or ""),
        )

    try:
        recorder = await sync_to_async(start)()
    except Exception as exc:  # noqa: BLE001 - no record, no turn
        _log_failure("turn refused: its record could not be created", exc)
        yield error_event(RecordUnavailable(), language)
        return

    finish = sync_to_async(recorder.finish)
    events = run(request, data, replace(entry, recorder=recorder))
    try:
        async for event in events:
            # The end is on record before the browser sees it.
            if event["type"] == "error":
                await finish("failed", str(event.get("category") or event.get("error")))
            elif event["type"] == "done":
                if not await finish("completed"):
                    raise RecordUnavailable()
            elif event["type"] == "chunk" and recorder.shown(event["text"]):
                await sync_to_async(recorder.save_reply)()
            yield event
        if not recorder.finished:
            await finish("completed")
    except TransportError as exc:
        await finish("failed", exc.category)
        yield error_event(exc, language)
    except Exception as exc:
        await finish("failed", f"{type(exc).__name__}: {exc}")
        raise
    finally:
        if not recorder.finished:  # cancelled or closed: the browser left
            await asyncio.shield(finish("interrupted"))
        await events.aclose()


# EOF
