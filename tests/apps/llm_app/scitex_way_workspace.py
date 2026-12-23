"""A SciTeX Workspace stand-in and a pane turn for the SciTeX-way gate tests.

``WorkspaceRunner`` has ``run_in_user_allocation``'s signature. A tool call
(the MCP client's argv) does what the tool would do in the Workspace: it
writes the files its arguments name into the project (a figure tool's
``output_path`` too, reported back as ``image_path``, as FigRecipe does) and
answers in the client's output format. With ``elsewhere``, the figure lands
in that folder instead: a Workspace that does not see the project (run12 on
dev, 2026-12-22: the private compute home). Every other command (the lint) runs for real, as a
subprocess in the project's folder, with this interpreter in place of the
container's ``python``: so the lint is the real ``scitex-dev`` installed
beside it. No mocks: the real ``ensure_workspace``, run path, tree compare,
step runner and turn run against it.
"""

from __future__ import annotations

import itertools
import json
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from asgiref.sync import async_to_sync
from django.contrib.auth.models import User
from django.test import override_settings

from apps.infra.llm_app.assistant import container_operations as co
from apps.infra.llm_app.assistant.actions import ActionContext
from apps.infra.project_app.models import Project
from tests.apps.console_app.services.recording_workspace import RUNNING, Workspace

_users = itertools.count()

#: The code a tool writes, by template: raw matplotlib, and the SciTeX way.
TEMPLATES = {
    "matplotlib": "import matplotlib.pyplot as plt\n\nplt.plot([1, 2])\n",
    "figrecipe": (
        "import figrecipe as fr\n\n\ndef main():\n    fig, ax = fr.subplots()\n"
        '    ax.plot([1, 2])\n    fr.save(fig, "a.png", caption="A line.")\n\n\n'
        'if __name__ == "__main__":\n    main()\n'
    ),
}
#: The bytes a figure tool writes (a PNG signature is enough here).
PNG = b"\x89PNG\r\n\x1a\n"
WRITE = "session_script_write"
FIGURE = "figrecipe_plt_plot"
TOOLS = [
    co.ToolSpec(
        WRITE,
        "Write a script into the project.",
        {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "code": {"type": "string"},
                "template": {"type": "string"},
            },
        },
    ),
    co.ToolSpec(
        FIGURE,
        "Create a figure from a spec.",
        {
            "type": "object",
            "properties": {
                "spec": {"type": "object"},
                "output_path": {"type": "string"},
            },
        },
    ),
]


@pytest.fixture
def way_pane(tmp_path):
    """Container tools on and offered on every page; a fresh sandbox image."""
    image = tmp_path / f"sandbox-{uuid.uuid4().hex}"
    image.mkdir()
    with override_settings(
        BASE_DIR=tmp_path,
        SINGULARITY_IMAGE_PATH=str(image),
        SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=True,
        SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS=(),
        SCITEX_HUB_ASSISTANT_CONTAINER_CONFIRM_VERBS=("delete",),
        SCITEX_HUB_ASSISTANT_APP_TOOLS={"*": ["*"]},
        SCITEX_HUB_ASSISTANT_ACTION_MODULES=(),
        SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(),
        SCITEX_API_ENABLED_OPERATIONS=(),
        SCITEX_HUB_MANAGED_ASSISTANT_ENABLED=True,
        SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS=True,
    ):
        yield tmp_path


class WorkspaceRunner:
    """The user's Workspace: runs a tool's effect, or a command for real."""

    def __init__(
        self,
        python: str = sys.executable,
        env: dict | None = None,
        elsewhere: Path | None = None,
        error: str = "",
    ):
        self.python, self.env, self.calls = python, env, []
        self.elsewhere = elsewhere
        #: A tool call answers this error instead (the MCP ``isError``).
        self.error = error

    def __call__(
        self, username, inner_cmd, project_dir, timeout=300, log_callback=None,
        *, job_id, container_path=None,
    ):  # fmt: skip
        self.calls.append(list(inner_cmd))
        if inner_cmd[3] == co.CLIENT_SOURCE:
            return self._tool(json.loads(inner_cmd[6]), Path(project_dir))
        done = subprocess.run(
            [self.python, *inner_cmd[1:]],
            cwd=project_dir,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=self.env,
        )
        return {"stdout": done.stdout + done.stderr, "returncode": done.returncode}

    @property
    def tool_calls(self) -> list:
        return [c for c in self.calls if c[3] == co.CLIENT_SOURCE]

    def _tool(self, arguments: dict, root: Path) -> dict:
        if self.error:
            payload = {"is_error": True, "content": [self.error]}
            return {"stdout": co.MARK + json.dumps(payload), "returncode": 0}
        written = []
        if arguments.get("path"):
            code = arguments.get("code") or TEMPLATES[arguments.get("template", "")]
            target = root / arguments["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(code)
            written.append(arguments["path"])
        reported = {}
        if arguments.get("output_path"):
            target = (self.elsewhere or root) / arguments["output_path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(PNG)
            reported = {"image_path": arguments["output_path"], "success": True}
        payload = {
            "is_error": False,
            "content": [json.dumps({"written": written, **reported})],
        }
        return {"stdout": co.MARK + json.dumps(payload), "returncode": 0}


def project_context():
    """The user's own project ``lab`` and its folder (BASE_DIR is the test's)."""
    from django.conf import settings

    user = User.objects.create_user(f"way-user-{next(_users)}")
    project = Project.objects.create(name="lab", slug="lab", owner=user)
    root = Path(settings.BASE_DIR) / "data" / "users" / user.username / "proj" / "lab"
    root.mkdir(parents=True)
    ctx = ActionContext(
        request=None,
        user=user,
        project=project,
        page="/apps/seri/",
        clearance="internal",
    )
    return ctx, root


def workspace_actions(ctx, runner: WorkspaceRunner) -> list:
    """The container tools as the pane offers them, run by *runner*."""
    from django.conf import settings

    workspace = Workspace([RUNNING], recorded=str(settings.SINGULARITY_IMAGE_PATH))
    parts = co.Container(
        runner=runner,
        workspace=workspace.ensure,
        # The project as this host sees it: the runner is on this host.
        project_dirs=lambda ctx, root: [str(root)],
    )
    return co.container_actions(ctx, catalogue=TOOLS, container=parts)


def call(call_id: str, name: str, arguments: dict) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(arguments)},
    }


def pane_turn(entry, ctx, actions, prompt: str) -> list[dict]:
    """The events of one pane turn on *entry* with *actions* (the real loop)."""
    from apps.infra.llm_app.assistant.turn import assistant_events

    messages = [
        {"role": "system", "content": "You are SciTeX Cloud Agent."},
        {"role": "user", "content": prompt},
    ]

    async def collect():
        return [
            event
            async for event in assistant_events(
                entry, messages, ctx=ctx, actions=actions, language="en"
            )
        ]

    return async_to_sync(collect)()


def chunks(events) -> list[str]:
    return [e.get("text") for e in events if e["type"] == "chunk"]


# EOF
