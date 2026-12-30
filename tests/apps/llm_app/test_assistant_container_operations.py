"""The pane runs SciTeX tools in the user's Apptainer container, for the project.

Operator, 2026-12-21 (uid 3339, "1a"): the web AI pane uses every SciTeX
package's tools by running them inside the user's container, with settings
choosing which; 2026-12-22 (uids 3352-3354): "make a figure" means FigRecipe
makes it in the project. Real pieces only: a real user and project, Django's
real cache, the pane's real tool selection, and a runner that is a plain
function standing in for the container (it records the command and answers
with the client's output format).
"""

import itertools
import json
import subprocess
import sys
import uuid

import pytest
from django.contrib.auth.models import User
from django.test import override_settings

from apps.infra.llm_app.assistant import container_operations as co
from apps.infra.llm_app.assistant.actions import (
    ActionContext,
    candidate_actions,
    run_action,
)
from apps.infra.organizations_app.models import Organization
from apps.infra.project_app.models import Project, ProjectMembership
from tests.apps.console_app.services.recording_workspace import (
    JOB,
    RUNNING,
    Workspace,
)

pytestmark = pytest.mark.django_db
_users = itertools.count()

#: A trimmed sample of what ``list`` returned from ``scitex mcp start``.
TOOLS = [
    {
        "name": "figrecipe_plt_plot",
        "description": "Create a publication-ready matplotlib figure from a "
        "single declarative spec dict.",
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "spec": {"type": "object", "additionalProperties": True},
                "output_path": {"type": "string"},
            },
            "required": ["spec"],
        },
    },
    {
        "name": "stats_run_test",
        "description": "Execute a statistical test on provided data.",
        "schema": {
            "type": "object",
            "properties": {"test_name": {"type": "string"}},
            "required": ["test_name"],
        },
    },
    {
        "name": "scholar_scholar_search_papers",
        "description": "Search papers.",
        "schema": {"type": "object", "properties": {"query": {"type": "string"}}},
    },
    {
        "name": "writer_writer_figures_remove",
        "description": "Remove a figure from the manuscript.",
        "schema": {"type": "object", "properties": {"name": {"type": "string"}}},
    },
    {
        "name": "hub_project_delete",
        "description": "Delete a Hub project.",
        "schema": {"type": "object", "properties": {}},
    },
]
SPECS = [co.ToolSpec(t["name"], t["description"], t["schema"]) for t in TOOLS]
SPEC_ARGS = {"spec": {"plots": [{"type": "line", "x": [0, 1], "y": [1, 2]}]}}


@pytest.fixture
def pane(tmp_path):
    """The container tools switched on and offered on every page.

    The image is a fresh sandbox folder, so its version (the catalogue's
    cache key) is this test's own and starts with an empty catalogue.
    """
    image = tmp_path / f"sandbox-{uuid.uuid4().hex}"
    image.mkdir()
    with override_settings(
        BASE_DIR=tmp_path,
        SINGULARITY_IMAGE_PATH=str(image),
        SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=True,
        SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS=(),
        SCITEX_HUB_ASSISTANT_CONTAINER_TIMEOUT_SECONDS=90,
        SCITEX_HUB_ASSISTANT_APP_TOOLS={"*": ["*"]},
        SCITEX_HUB_ASSISTANT_ACTION_MODULES=(),
        SCITEX_HUB_CHAT_PROJECT_API_PACKAGES=(),
        SCITEX_API_ENABLED_OPERATIONS=(),
    ):
        yield tmp_path


def _user(groups: dict | None = None):
    user = User.objects.create_user(f"box-user-{next(_users)}")
    if groups is not None:
        user.profile.mcp_preferences = groups
        user.profile.save(update_fields=["mcp_preferences"])
    return user


def _context(page: str = "/apps/seri/", groups: dict | None = None):
    return ActionContext(request=None, user=_user(groups), page=page)


def _project_context(base):
    """A context with the user's own project ``lab``, and its folder."""
    user = _user()
    project = Project.objects.create(name="lab", slug="lab", owner=user)
    root = base / "data" / "users" / user.username / "proj" / "lab"
    root.mkdir(parents=True)
    ctx = ActionContext(request=None, user=user, project=project, page="/apps/seri/")
    return ctx, root


def _offered(ctx=None, **settings) -> set:
    with override_settings(**settings):
        return {
            a.name for a in co.container_actions(ctx or _context(), catalogue=SPECS)
        }


def _collaborator_context(base):
    """A context of a collaborator with edit rights on another's project ``lab``."""
    ctx, root = _project_context(base)
    ctx.user = _user()
    ProjectMembership.objects.create(
        project=ctx.project, user=ctx.user, permission_level="write"
    )
    return ctx, root


def _org_context(base):
    """A context whose user owns ``lab`` of an organisation, and its folder.

    An organisation's project lives under ``data/organizations/<org>/proj``:
    it runs in the organisation's own Workspace, which mounts that home.
    """
    user = _user()
    org = Organization.objects.create(
        name=f"Lab {user.username}", slug=f"lab-{user.username}"
    )
    project = Project.objects.create(name="lab", slug="lab", owner=user, org_owner=org)
    root = base / "data" / "organizations" / org.slug / "proj" / "lab"
    root.mkdir(parents=True)
    ctx = ActionContext(request=None, user=user, project=project, page="/apps/seri/")
    return ctx, root


class Recorder:
    """A runner: records each call and its Workspace job, answers with *stdout*."""

    def __init__(self, stdout: str, returncode: int = 0):
        self.stdout, self.returncode, self.calls = stdout, returncode, []
        self.jobs, self.images = [], []

    def __call__(
        self, username, inner_cmd, project_dir, timeout=300, log_callback=None,
        *, job_id, container_path=None,
    ):  # fmt: skip
        self.calls.append((username, inner_cmd, project_dir, timeout))
        self.jobs.append(job_id)
        self.images.append(container_path)
        return {"stdout": self.stdout, "returncode": self.returncode}


def _workspace() -> Workspace:
    """The user's SciTeX Workspace, running the shared image (the project's)."""
    from django.conf import settings

    return Workspace([RUNNING], recorded=str(settings.SINGULARITY_IMAGE_PATH))


def _marked(payload) -> str:
    return "noise before\n" + co.MARK + json.dumps(payload) + "\nnoise after"


OK = _marked({"is_error": False, "content": ['{"path": "figures/a.png"}']})


def _run(base, recorder, name="figrecipe_plt_plot", arguments=None, context=None):
    ctx, root = (context or _project_context)(base)
    action = {
        a.name: a
        for a in co.container_actions(
            ctx,
            catalogue=SPECS,
            container=co.Container(runner=recorder, workspace=_workspace().ensure),
        )
    }[name]
    return (
        run_action(action, ctx, SPEC_ARGS if arguments is None else arguments),
        ctx,
        root,
    )


# --- which tools are offered ------------------------------------------------


def test_the_default_groups_offer_figrecipe(pane):
    # Arrange
    groups = ()
    # Act
    offered = _offered(SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS=groups)
    # Assert
    assert "figrecipe_plt_plot" in offered


def test_a_configured_hub_group_is_still_never_offered(pane):
    # Arrange
    groups = ("hub", "stats")
    # Act
    offered = _offered(SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS=groups)
    # Assert
    assert offered == {"stats_run_test"}


def test_a_group_the_user_switched_off_is_not_offered(pane):
    # Arrange
    ctx = _context(groups={"STATS": False})
    # Act
    offered = _offered(ctx)
    # Assert
    assert "stats_run_test" not in offered


def test_switching_off_plt_switches_off_figrecipe(pane):
    # Arrange
    ctx = _context(groups={"PLT": False})
    # Act
    offered = _offered(ctx)
    # Assert
    assert "figrecipe_plt_plot" not in offered


def test_without_app_patterns_only_the_figure_tools_are_offered(pane):
    # Arrange
    tools = {}
    # Act
    offered = _offered(SCITEX_HUB_ASSISTANT_APP_TOOLS=tools)
    # Assert
    assert offered == {"figrecipe_plt_plot"}


def test_an_app_pattern_adds_its_tools_to_the_figure_tools(pane):
    # Arrange
    tools = {"seri": ["stats_*"]}
    # Act
    offered = _offered(SCITEX_HUB_ASSISTANT_APP_TOOLS=tools)
    # Assert
    assert offered == {"figrecipe_plt_plot", "stats_run_test"}


def test_an_app_not_in_the_map_gets_only_the_figure_tools_without_a_star(pane):
    # Arrange
    ctx = _context(page="/apps/other/")
    # Act
    offered = _offered(ctx, SCITEX_HUB_ASSISTANT_APP_TOOLS={"seri": ["*"]})
    # Assert
    assert offered == {"figrecipe_plt_plot"}


def test_the_star_pattern_offers_every_allowed_tool(pane):
    # Arrange
    tools = {"*": ["*"]}
    # Act
    offered = _offered(SCITEX_HUB_ASSISTANT_APP_TOOLS=tools)
    # Assert
    assert offered == {t["name"] for t in TOOLS} - {"hub_project_delete"}


def test_with_the_kill_switch_off_nothing_is_offered(pane):
    # Arrange
    switch = False
    # Act
    offered = _offered(SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED=switch)
    # Assert
    assert offered == set()


# --- the catalogue ----------------------------------------------------------


def _empty_cache_offer(base):
    ctx, root = _project_context(base)
    asked = []
    parts = co.Container(
        refresh=lambda user, project, where: asked.append((user, project, where))
    )
    offered = co.container_actions(ctx, container=parts)
    return offered, asked, ctx, root


def test_an_empty_catalogue_offers_no_container_tool(pane):
    # Arrange
    base = pane
    # Act
    offered, _asked, _ctx, _root = _empty_cache_offer(base)
    # Assert
    assert offered == []


def test_an_empty_catalogue_asks_for_a_refresh_for_the_project(pane):
    # Arrange
    base = pane
    # Act
    _offered_now, asked, ctx, root = _empty_cache_offer(base)
    # Assert
    assert asked == [(ctx.user, ctx.project, root)]


def test_a_stored_catalogue_is_offered_for_its_image(pane):
    # Arrange
    co.store_catalogue(co.image_version(), TOOLS)
    # Act
    offered = {a.name for a in co.container_actions(_context())}
    # Assert
    assert "figrecipe_plt_plot" in offered


def test_the_catalogue_never_keeps_a_never_offered_group(pane):
    # Arrange
    version = co.image_version()
    co.store_catalogue(version, TOOLS)
    # Act
    kept = {t.name for t in co.catalogue(version)}
    # Assert
    assert "hub_project_delete" not in kept


def test_refresh_stores_what_list_returned(pane):
    # Arrange
    listed = Recorder(_marked(TOOLS[:2]))
    # Act
    ctx, root = _project_context(pane)
    count = co.refresh_catalogue(
        ctx.user, ctx.project, root, runner=listed, workspace=_workspace().ensure
    )
    # Assert
    assert count == 2


def test_an_existing_action_name_wins_over_a_container_tool(pane):
    # Arrange: the test module's own ``test_echo`` and a container tool of that name.
    co.store_catalogue(co.image_version(), [{"name": "test_echo", "schema": {}}])
    modules = ("tests.apps.llm_app.assistant_test_actions",)
    # Act
    with override_settings(
        SCITEX_HUB_ASSISTANT_ACTION_MODULES=modules,
        SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS=("test",),
    ):
        echo = [a for a in candidate_actions(_context()) if a.name == "test_echo"]
    # Assert
    assert [a.app for a in echo] == ["Test"]


# --- each action ------------------------------------------------------------


def _action(name):
    return {a.name: a for a in co.container_actions(_context(), catalogue=SPECS)}[name]


def test_a_tool_that_may_write_needs_edit_rights(pane):
    # Arrange
    name = "figrecipe_plt_plot"
    # Act
    action = _action(name)
    # Assert
    assert (action.needs_project, action.needs_edit) == (True, True)


def test_a_tool_that_only_searches_needs_view_rights(pane):
    # Arrange
    name = "scholar_scholar_search_papers"
    # Act
    action = _action(name)
    # Assert
    assert action.needs_edit is False


def test_a_download_tool_counts_as_writing():
    # Arrange: it puts a PDF in the project.
    name = "scholar_scholar_download_pdf"
    # Act
    reads = co.only_reads(name)
    # Assert
    assert reads is False


def test_a_remove_tool_waits_for_the_user_as_a_delete(pane):
    # Arrange
    name = "writer_writer_figures_remove"
    # Act
    action = _action(name)
    # Assert
    assert (action.destructive, action.exposing) == (True, False)


def test_a_run_tool_waits_for_the_user(pane):
    # Arrange
    name = "stats_run_test"
    # Act
    action = _action(name)
    # Assert
    assert action.needs_confirmation


def test_making_a_figure_runs_without_asking(pane):
    # Arrange
    name = "figrecipe_plt_plot"
    # Act
    action = _action(name)
    # Assert
    assert not action.needs_confirmation


def test_the_tool_s_schema_is_its_parameters(pane):
    # Arrange
    name = "figrecipe_plt_plot"
    # Act
    action = _action(name)
    # Assert
    assert action.parameters == TOOLS[0]["schema"]


def test_a_long_description_is_trimmed(pane):
    # Arrange
    long = co.ToolSpec("stats_describe_data", "x" * 1_000, {})
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_APP_TOOLS={"*": ["*"]}):
        (action,) = co.container_actions(_context(), catalogue=[long])
    # Assert
    assert len(action.description) == 300


# --- running one ------------------------------------------------------------


def test_run_sends_the_client_and_the_call_to_the_container(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    _result, ctx, _root = _run(pane, recorder)
    # Assert
    assert recorder.calls[0][1] == [
        "python", "-I", "-c", co.CLIENT_SOURCE,
        "call", "figrecipe_plt_plot", json.dumps(SPEC_ARGS),
        "--timeout", "80",
        "--cd", f"/home/{ctx.user.username}/proj/lab",
    ]  # fmt: skip


def test_run_works_in_the_project_root(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    _result, _ctx, root = _run(pane, recorder)
    # Assert
    assert recorder.calls[0][2] == root


def test_run_uses_the_configured_timeout(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    _run(pane, recorder)
    # Assert
    assert recorder.calls[0][3] == 90


def test_a_collaborator_s_project_is_looked_for_in_the_owner_s_home(pane):
    # Arrange
    ctx, root = _collaborator_context(pane)
    # Act
    dirs = co.container_project_dirs(ctx, root)
    # Assert
    assert dirs == [f"/home/{ctx.project.owner.username}/proj/lab"]


def test_an_own_project_runs_in_the_user_s_workspace(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    _run(pane, recorder)
    # Assert
    assert recorder.jobs == [JOB]


def test_an_own_project_is_looked_for_only_in_the_user_s_home(pane):
    # Arrange
    ctx, root = _project_context(pane)
    # Act
    dirs = co.container_project_dirs(ctx, root)
    # Assert
    assert dirs == [f"/home/{ctx.user.username}/proj/lab"]


def test_a_collaborator_s_project_runs_in_the_owner_s_workspace(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    _result, ctx, _root = _run(pane, recorder, context=_collaborator_context)
    # Assert
    assert recorder.calls[0][0] == ctx.project.owner.username


def test_a_collaborator_s_result_says_whose_workspace_and_for_whom(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    result, ctx, _root = _run(pane, recorder, context=_collaborator_context)
    # Assert
    assert result.data["ran_on"] == (
        f"ran in {ctx.project.owner.username}'s SciTeX Workspace for "
        f"{ctx.user.username} (job {JOB})"
    )


def test_a_collaborator_s_tool_works_in_the_owner_s_home(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    _result, ctx, _root = _run(pane, recorder, context=_collaborator_context)
    # Assert
    assert recorder.calls[0][1][-2:] == [
        "--cd", f"/home/{ctx.project.owner.username}/proj/lab"
    ]  # fmt: skip


def test_a_collaborator_s_run_works_in_the_owner_s_project_root(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    _result, _ctx, root = _run(pane, recorder, context=_collaborator_context)
    # Assert
    assert recorder.calls[0][2] == root


def test_an_organisation_s_project_is_looked_for_in_the_organisation_s_home(pane):
    # Arrange
    ctx, root = _org_context(pane)
    # Act
    dirs = co.container_project_dirs(ctx, root)
    # Assert
    assert dirs == [f"/home/{ctx.project.org_owner.slug}/proj/lab"]


def test_an_organisation_s_project_runs_in_the_organisation_s_workspace(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    _result, ctx, _root = _run(pane, recorder, context=_org_context)
    # Assert
    assert recorder.calls[0][0] == ctx.project.org_owner.slug


def test_an_organisation_s_result_says_whose_workspace_and_for_whom(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    result, ctx, _root = _run(pane, recorder, context=_org_context)
    # Assert
    assert result.data["ran_on"] == (
        f"ran in {ctx.project.org_owner.slug}'s SciTeX Workspace for "
        f"{ctx.user.username} (job {JOB})"
    )


def test_an_organisation_s_tool_works_in_the_organisation_s_home(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    _result, ctx, _root = _run(pane, recorder, context=_org_context)
    # Assert
    assert recorder.calls[0][1][-2:] == [
        "--cd", f"/home/{ctx.project.org_owner.slug}/proj/lab"
    ]  # fmt: skip


def test_an_organisation_s_run_works_in_the_organisation_s_folder(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    _result, _ctx, root = _run(pane, recorder, context=_org_context)
    # Assert
    assert recorder.calls[0][2] == root


def test_the_marked_line_among_noise_is_the_result(pane):
    # Arrange
    recorder = Recorder(OK)
    # Act
    result, _ctx, _root = _run(pane, recorder)
    # Assert
    assert (result.data["ok"], result.data["result"]) == (
        True,
        {"path": "figures/a.png"},
    )


def test_no_marked_line_is_an_error(pane):
    # Arrange
    recorder = Recorder("Traceback: mcp is not installed", returncode=1)
    # Act
    result, _ctx, _root = _run(pane, recorder)
    # Assert
    assert result.data["error"].startswith("The SciTeX tool exited with code 1.")


def test_a_tool_error_is_an_error(pane):
    # Arrange
    recorder = Recorder(_marked({"is_error": True, "content": ["bad spec"]}))
    # Act
    result, _ctx, _root = _run(pane, recorder)
    # Assert
    assert (result.data["ok"], result.data["error"]) == (False, "bad spec")


def test_parse_reads_only_the_last_marked_line():
    # Arrange
    stdout = f"{co.MARK}[1]\nwarning\n{co.MARK}[2]\n"
    # Act
    payload, _error = co.parse_output({"stdout": stdout, "returncode": 0})
    # Assert
    assert payload == [2]


def test_a_clean_exit_without_a_marked_line_is_an_error():
    # Arrange
    result = {"stdout": "", "returncode": 0}
    # Act
    _payload, error = co.parse_output(result)
    # Assert
    assert error == "The SciTeX tool gave no result."


# --- the client itself (run for real, on paths that need no scitex) -------


def _client(*argv: str) -> dict:
    done = subprocess.run(
        [sys.executable, "-I", "-c", co.CLIENT_SOURCE, *argv],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return {"stdout": done.stdout + done.stderr, "returncode": done.returncode}


def test_the_client_answers_a_bad_argv_with_its_usage():
    # Arrange
    argv = ("frobnicate",)
    # Act
    payload, _error = co.parse_output(_client(*argv))
    # Assert
    assert payload == {
        "is_error": True,
        "content": ["usage: list | call <tool> <json>"],
    }


def test_the_client_says_when_the_project_folder_is_not_visible(tmp_path):
    # Arrange
    missing = str(tmp_path / "not-there")
    # Act
    payload, _error = co.parse_output(
        _client("call", "figrecipe_plt_plot", "{}", "--timeout", "30", "--cd", missing)
    )
    # Assert
    assert payload["content"] == [
        f"The project folder is not visible in the container (looked in {missing})."
    ]


def test_the_client_exits_cleanly_after_its_result():
    # Arrange
    argv = ("frobnicate",)
    # Act
    result = _client(*argv)
    # Assert
    assert result["returncode"] == 0


# EOF
