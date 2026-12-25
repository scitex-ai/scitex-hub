"""How long the pane waits for one app step, and what it says when it stops.

Measured on dev 2026-12-21: an app operation that legitimately took 120.8 s
finished ``ok``, but the pane had stopped waiting at 120 s and showed "timed
out", so the model believed it had failed and ran it again. Two rules follow:

* An action may declare how long it takes (``AssistantAction.timeout_seconds``;
  an app operation's comes from its ``compute_cost``, app_operations.py). The
  pane waits that long, capped by ``SCITEX_HUB_ASSISTANT_STEP_MAX_TIMEOUT_SECONDS``.
* A step the pane stops waiting for is ``running``, not failed: the user and
  the model are told it is still working, and its logged step
  (``models.AssistantStep``) gets the real outcome once the worker finishes.

Split out of turn.py (size); turn.py runs the step and logs it.
"""

from __future__ import annotations

import dataclasses
import logging
import threading
import time

from django.conf import settings
from django.db import close_old_connections
from django.utils import translation
from django.utils.translation import gettext as _

from .actions import ActionResult, AssistantAction, is_safe_open_url, run_action
from .skill_budget import is_read
from .step_progress import StepProgress

logger = logging.getLogger(__name__)

#: The Hub's wait for one step, and the longest wait an action may declare.
DEFAULT_STEP_TIMEOUT_SECONDS = 120
DEFAULT_STEP_MAX_TIMEOUT_SECONDS = 600


def _setting(name: str, default: int) -> int:
    try:
        value = int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def step_limit(action: AssistantAction) -> int:
    """Seconds the pane waits for ``action``: the Hub's step limit, or the
    action's declared ``timeout_seconds`` when longer, capped by
    ``SCITEX_HUB_ASSISTANT_STEP_MAX_TIMEOUT_SECONDS``."""
    base = _setting(
        "SCITEX_HUB_ASSISTANT_STEP_TIMEOUT_SECONDS", DEFAULT_STEP_TIMEOUT_SECONDS
    )
    declared = action.timeout_seconds
    if not isinstance(declared, (int, float)) or isinstance(declared, bool):
        return base
    cap = _setting(
        "SCITEX_HUB_ASSISTANT_STEP_MAX_TIMEOUT_SECONDS",
        DEFAULT_STEP_MAX_TIMEOUT_SECONDS,
    )
    return max(base, min(int(declared), cap))


def status_of(result: ActionResult) -> str:
    return "ok" if result.ok else "failed"


def still_running(seconds: int, language: str | None = None) -> ActionResult:
    """The result of a step the pane stopped waiting for: not a failure."""
    with translation.override(language or translation.get_language()):
        note = _(
            "Still working (%(seconds)d s so far). The result will be shown "
            "when it finishes."
        ) % {"seconds": seconds}
    return ActionResult(
        {
            "ok": None,
            "running": True,
            "elapsed_seconds": seconds,
            "message": "The step is still running; it has NOT failed. Do not "
            "run it again. Tell the user it is still working and that its "
            "result will appear in the app when it is done.",
            "note": note,
        }
    )


class StepRun:
    """One action run in a worker thread, handed over between pane and worker.

    The worker thread cannot be killed. When the pane stops waiting it logs
    the step ``running`` and hands that log entry over (:meth:`gave_up`);
    whichever side comes second writes the real outcome onto it.
    """

    def __init__(self, action: AssistantAction, ctx, arguments):
        self.action, self.ctx, self.arguments = action, ctx, arguments
        self.started = time.monotonic()
        #: What the step says it is doing (its own; steps never share one).
        self.progress = StepProgress()
        self._lock = threading.Lock()
        self._result: ActionResult | None = None
        self._ms = 0
        self._step = None

    def work(self) -> ActionResult:
        """The worker thread: run the action; if the pane gave up, log the end.

        The project files the step creates, modifies or deletes are announced
        to the project's open Files panes as the AI's (``file_changes``),
        whichever app's code wrote them.
        """
        from apps.infra.project_app.models import Project
        from apps.infra.project_app.services import file_changes, project_work

        from .lint_feedback import lint_step
        from .project_operations import PROJECTS_START_OVER
        from .step_files import annotate_step

        project = self.ctx.project if isinstance(self.ctx.project, Project) else None
        if is_read(self.action) or file_changes.only_reads(
            self.action.operation or self.action.name
        ):
            project = None  # a read changes nothing: no tree walk around it
        # Starting over takes the project's lock for itself alone.
        starts_over = self.action.operation == PROJECTS_START_OVER
        try:
            with (
                project_work.working(None if starts_over else project),
                file_changes.recorded(
                    project, actor=file_changes.ACTOR_AGENT, source="assistant"
                ) as changes,
            ):
                watched = dataclasses.replace(
                    self.ctx, report_step=self.progress.report
                )
                result = run_action(self.action, watched, self.arguments)
            result.changed = tuple(changes)
            # What it really left in the project, not what it claims (step_files).
            annotate_step(self.action, self.ctx, result)
            # The code it wrote is linted where it ran, before the model reads it.
            lint_step(self.action, self.ctx, result)
            with self._lock:
                self._result = result
                self._ms = int((time.monotonic() - self.started) * 1000)
                step = self._step
            if step is not None:
                self._finish(step)
            return result
        finally:
            close_old_connections()

    def gave_up(self, step) -> None:
        """The pane logged ``step`` as running; record the end if it came first."""
        if step is None:
            return
        with self._lock:
            ended = self._result is not None
            if not ended:
                self._step = step
        if ended:
            self._finish(step)

    def _finish(self, step) -> None:
        from apps.infra.llm_app.models import AssistantStep

        from .step_records import step_detail

        result = self._result
        link = result.link_url if is_safe_open_url(result.link_url) else ""
        status = status_of(result)
        try:
            AssistantStep.objects.filter(pk=step.pk).update(
                status=status,
                duration_ms=self._ms,
                result_url=link[:500],
                result_text=step_detail(self.action, result, status),
            )
        except Exception:  # noqa: BLE001 - measurement must not break the answer
            logger.exception("assistant step outcome not recorded")
        finally:
            close_old_connections()
        logger.info(
            "assistant step ended after the pane stopped waiting: "
            "turn=%s name=%s status=%s ms=%s",
            getattr(self.ctx, "turn_id", None),
            self.action.name,
            status_of(result),
            self._ms,
        )


# EOF
