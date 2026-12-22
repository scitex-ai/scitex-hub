"""A recording SciTeX Workspace and runner for tests of where tools run.

``Workspace`` supplies the parts of ``user_workspace.Parts`` (its states in
order, its job, the image recorded at its start), records ``"start"`` and
whose Workspace was read and started (``accounts``, ``started``); ``Runner`` has ``run_in_user_allocation``'s signature and
records ``("run", job_id)`` in the same list, so the order of start and run
is visible. Plain objects, no mocks: the real ``ensure_workspace`` runs
against them.
"""

from __future__ import annotations

from apps.workspace.console_app.services import user_workspace as uw

JOB = "4242"
RUNNING = {"state": "running"}
STOPPED = {"state": "stopped"}
STARTING = {"state": "starting"}


class Workspace:
    """A SciTeX Workspace answering *states* in order, then the last one."""

    def __init__(
        self, states, *, recorded="", jobs=(JOB,), events=None, busy="terminal",
        restarts_on="",
    ):  # fmt: skip
        self.states = list(states)
        self.events = events if events is not None else []
        self.recorded, self.jobs, self.now = recorded, list(jobs), 0.0
        #: The accounts whose Workspace was read, and started (usernames).
        self.accounts, self.started = [], []
        #: ``start`` replaced: e.g. the real ``user_workspace._start``.
        self.start_with = None
        #: Why it may not be restarted ("": unused), and the image recorded
        #: by a restart.
        self.busy, self.restarts_on = busy, restarts_on
        self.programs = []

    def status(self, user):
        self.accounts.append(user.username)
        return self.states.pop(0) if len(self.states) > 1 else self.states[0]

    def start(self, user, project):
        self.events.append("start")
        self.started.append(user.username)

    def restart(self, user, project):
        if not self.busy:
            self.events.append("restart")
            self.recorded = self.restarts_on
        return {"busy": self.busy, "programs": self.programs}

    def sleep(self, seconds):
        self.now += seconds

    def parts(self) -> uw.Parts:
        """These parts; whether an image can be started is the real answer
        (``workspace_image.node_path``)."""
        return uw.Parts(
            status=self.status,
            start=self.start_with or self.start,
            restart=self.restart,
            find_jobs=lambda username: list(self.jobs),
            recorded_image=lambda job_id: self.recorded or None,
            sleep=self.sleep,
            clock=lambda: self.now,
        )

    def ensure(self, owner, project, image, *, caller=None, on_progress=None):
        """``ensure_workspace``'s signature: the real one, on these parts."""
        return uw.ensure_workspace(
            owner, project, image, caller=caller, on_progress=on_progress,
            parts=self.parts(),
        )  # fmt: skip


class Runner:
    """A runner: records ``("run", job_id)`` and the call, answers *result*."""

    def __init__(self, events=None, result=None):
        self.events = events if events is not None else []
        self.result = result or {"success": True, "returncode": 0, "stdout": ""}
        self.calls = []

    def __call__(
        self, username, inner_cmd, project_dir, timeout=300, log_callback=None,
        *, job_id, container_path=None,
    ):  # fmt: skip
        self.events.append(("run", job_id))
        self.calls.append(
            {"username": username, "inner_cmd": inner_cmd, "project_dir": project_dir,
             "timeout": timeout, "job_id": job_id, "container_path": container_path}
        )  # fmt: skip
        return dict(self.result)


# EOF
