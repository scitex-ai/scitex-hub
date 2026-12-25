"""What a step is doing while it runs, for the pane to show at once.

A step of 20 to 60 s used to show nothing until its end. An app's operation
can now say what it is doing: the request it is given carries a function when
the assistant pane is waiting for the answer::

    report = getattr(call.request, "scitex_report_step", None)
    if report:
        report("Reading the tables")
        ...
        report("Drawing 9 charts")

A new label ends the one before it. The pane draws them as the step's
sub-steps; the ``steps`` list of the result, when there is one, replaces them.
"""

from __future__ import annotations

import threading
import time

from .step_events import MAX_SUBSTEP_LABEL, MAX_SUBSTEPS

#: The request attribute an operation finds the reporter under.
REQUEST_ATTRIBUTE = "scitex_report_step"


class StepProgress:
    """The labels one running step has reported; written by its worker thread."""

    def __init__(self):
        self._lock = threading.Lock()
        self._labels: list[tuple[str, float]] = []

    def report(self, label: object) -> None:
        """The step now does *label*. Never fails the step that says it."""
        text = " ".join(str(label or "").split())[:MAX_SUBSTEP_LABEL]
        with self._lock:
            if not text or len(self._labels) >= MAX_SUBSTEPS:
                return
            if self._labels and self._labels[-1][0] == text:
                return
            self._labels.append((text, time.monotonic()))

    def steps(self) -> list[dict]:
        """``[{label, status, seconds}]``: the last one runs, the others are done."""
        with self._lock:
            labels = list(self._labels)
        steps = []
        for (label, began), (_next, ended) in zip(labels, labels[1:]):
            steps.append(
                {"label": label, "status": "ok", "seconds": round(ended - began, 1)}
            )
        if labels:
            steps.append({"label": labels[-1][0], "status": "running"})
        return steps


# EOF
