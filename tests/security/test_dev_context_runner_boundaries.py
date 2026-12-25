"""Execute the real context boundary with owned files and inert runtimes."""

import importlib.util
import json
import logging
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
SERVICES = ROOT / "apps/workspace/apps_app/services"
SCRIPT = ROOT / "apps/workspace/apps_app/scripts/run_dev_context.py"
CANARY = "owned-canary-not-a-real-credential"


def load_source(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    runner = load_source("owned_dev_runner", SERVICES / "dev_app_runner.py")
    helper = load_source(
        "owned_apptainer_builder",
        ROOT / "apps/workspace/console_app/services/apptainer_runner.py",
    )
    project = tmp_path / "project"
    project.mkdir()
    (project / "views.py").write_text("")
    state = SimpleNamespace(
        runner=runner,
        project=project,
        calls=[],
        paths=[],
        modes=[],
        contents=[],
        response=SimpleNamespace(
            returncode=0, stdout='{"success":true,"context":{"ok":true}}', stderr=""
        ),
        action=None,
        allocation=["123"],
    )
    loader = ModuleType("apps.workspace.apps_app.services.dev_app_loader")
    loader.resolve_dev_project_dir = lambda *_: project
    loader.app_package_dir = lambda folder: folder
    monkeypatch.setitem(sys.modules, loader.__name__, loader)
    allocations = ModuleType(
        "apps.workspace.console_app.services.terminal_broker.allocation"
    )
    allocations.Allocation = SimpleNamespace(
        find_existing_jobs=lambda _: state.allocation
    )
    monkeypatch.setitem(sys.modules, allocations.__name__, allocations)
    monkeypatch.setitem(
        sys.modules, "apps.workspace.console_app.services.apptainer_runner", helper
    )
    # The command of a root Hub drops to the account; not the subject here.
    helper.as_job_owner = lambda _, cmd: cmd
    monkeypatch.setattr(runner, "_generate_api_token", lambda _: CANARY)

    def capture(argv, **kwargs):
        path = project / Path(argv[-1]).name
        state.calls.append({"argv": list(argv), **kwargs})
        state.paths.append(path)
        state.modes.append(stat.S_IMODE(path.stat().st_mode))
        state.contents.append(path.read_text())
        if state.action:
            return state.action(path)
        return state.response

    monkeypatch.setattr(
        runner,
        "subprocess",
        SimpleNamespace(run=capture, TimeoutExpired=subprocess.TimeoutExpired),
    )
    state.install = SimpleNamespace(
        source_owner="owned-user",
        source_repo="review",
        module_name="dev__owner__review",
    )

    def invoke():
        return runner.run_dev_context(
            state.install, "owned-user", 7, "owned-project", {"q": "unchanged"}
        )

    state.invoke = invoke
    return state


def test_existing_symlink_cannot_overwrite_another_file(runtime, tmp_path):
    target = tmp_path / "outside-project.txt"
    target.write_text("preserve authored data")
    fixed = runtime.project / ".scitex_run_dev_context.py"
    fixed.symlink_to(target)
    runtime.invoke()
    assert (target.read_text(), fixed.is_symlink()) == ("preserve authored data", True)


def test_existing_fixed_helper_name_is_preserved(runtime):
    fixed = runtime.project / ".scitex_run_dev_context.py"
    fixed.write_text("authored file")
    runtime.invoke()
    assert fixed.read_text() == "authored file"


def test_overlapping_requests_use_distinct_owned_helpers(runtime):
    overlapping = []

    def nested(path):
        runtime.action = None
        runtime.invoke()
        overlapping.append(path.is_file())
        return runtime.response

    runtime.action = nested
    runtime.invoke()
    assert (
        len(set(runtime.paths)),
        overlapping,
        [p.exists() for p in runtime.paths],
    ) == (2, [True], [False, False])


def test_cleanup_does_not_unlink_a_replaced_file(runtime, tmp_path):
    replacement = tmp_path / "replacement"
    replacement.write_text("replacement must survive")

    def replace(path):
        os.replace(replacement, path)
        return runtime.response

    runtime.action = replace
    runtime.invoke()
    assert runtime.paths[0].read_text() == "replacement must survive"


def test_metadata_and_credentials_use_stdin_not_argv_or_logs(
    runtime, caplog
):
    runtime.install.module_name = "dev__literal,$(owned)"
    caplog.set_level(logging.DEBUG)
    runtime.invoke()
    call = runtime.calls[0]
    envelope = json.loads(call["input"])
    assert (
        CANARY not in str(call["argv"])
        and runtime.install.module_name not in str(call["argv"])
        and CANARY not in caplog.text
        and runtime.install.module_name not in caplog.text
        and envelope["app_env"]["SCITEX_API_TOKEN"] == CANARY
        and envelope["app_env"]["SCITEX_CURRENT_APP"] == runtime.install.module_name
        and envelope["payload"]["get_params"] == {"q": "unchanged"}
        and runtime.modes == [0o644]
        and CANARY not in runtime.contents[0]
    )


@pytest.mark.parametrize("returncode", [0, 1])
def test_untrusted_runtime_errors_are_not_logged(runtime, caplog, returncode):
    runtime.response = SimpleNamespace(
        returncode=returncode,
        stdout=json.dumps({"success": False, "error": CANARY}),
        stderr=CANARY,
    )
    caplog.set_level(logging.DEBUG)
    result = runtime.invoke()
    assert (result, CANARY in caplog.text, runtime.paths[0].exists()) == (
        {},
        False,
        False,
    )


def test_timeout_cleans_only_owned_helper(runtime):
    def timeout(path):
        raise subprocess.TimeoutExpired(["owned-runtime"], 1)

    runtime.action = timeout
    result = runtime.invoke()
    assert (result, runtime.paths[0].exists()) == ({}, False)


@pytest.mark.django_db  # the run is recorded in the Workspace's row
def test_runtime_exception_is_redacted_and_cleans_owned_helper(runtime, caplog):
    def fail(path):
        raise OSError(CANARY)

    runtime.action = fail
    caplog.set_level(logging.DEBUG)
    result = runtime.invoke()
    assert (result, CANARY in caplog.text, runtime.paths[0].exists()) == (
        {},
        False,
        False,
    )


def test_helper_write_error_cleans_exclusive_file(runtime, monkeypatch):
    def fail_mode(*args):
        raise OSError("owned staging failure")

    monkeypatch.setattr(runtime.runner.os, "fchmod", fail_mode)
    assert runtime.invoke() == {}
    assert runtime.calls == []
    assert [p.name for p in runtime.project.iterdir()] == ["views.py"]


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"PATH": "/untrusted"},
        {"SCITEX_API_TOKEN": 1},
        {"SCITEX_API_TOKEN": "bad\0value"},
    ],
)
def test_sandbox_initializes_only_allowlisted_env_before_import(tmp_path, extra):
    project = tmp_path / "project"
    project.mkdir()
    marker = tmp_path / "imported"
    (project / "views.py").write_text(
        "import os\nfrom pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('imported')\n"
        "AT_IMPORT = os.environ.get('SCITEX_API_TOKEN')\n"
        "def build_review_context(request, project):\n"
        " return {'token': AT_IMPORT, 'query': request.GET, 'project': project.slug}\n"
    )
    app_env = {
        "SCITEX_CURRENT_APP": "dev__owner__review",
        "SCITEX_API_TOKEN": CANARY,
        "SCITEX_API_URL": "http://owned.invalid",
    }
    app_env.update(extra)
    envelope = {
        "payload": {
            "function": "build_review_context",
            "username": "owned",
            "project_id": 7,
            "project_slug": "owned-project",
            "get_params": {"q": "original"},
        },
        "app_env": app_env,
    }
    helper = project / SCRIPT.name
    helper.write_text(SCRIPT.read_text())
    result = subprocess.run(
        [sys.executable, "-B", str(helper)],
        input=json.dumps(envelope),
        text=True,
        capture_output=True,
        timeout=20,
    )
    response = json.loads(result.stdout)
    if extra:
        assert (result.returncode, response["success"], marker.exists()) == (
            1,
            False,
            False,
        )
    else:
        assert (result.returncode, response) == (
            0,
            {
                "success": True,
                "context": {
                    "token": CANARY,
                    "query": {"q": "original"},
                    "project": "owned-project",
                },
            },
        )


@pytest.mark.django_db
def test_a_run_in_the_user_s_workspace_counts_as_its_activity(
    runtime, django_user_model
):
    # Arrange
    from apps.workspace.console_app.models import WorkloadSession

    runtime.allocation = ["4242"]
    row = WorkloadSession.objects.create(
        user=django_user_model.objects.create_user("owned-user"),
        workload="terminal",
        scheduler_job_id="4242",
        host="h",
    )
    # Act
    runtime.invoke()
    # Assert
    assert WorkloadSession.objects.get(pk=row.pk).tool_active_at is not None


# --- where the program runs ---------------------------------------------------


def test_without_a_workspace_nothing_runs(runtime):
    # Arrange
    runtime.allocation = []
    # Act
    with pytest.raises(runtime.runner.WorkspaceNotRunning) as told:
        runtime.invoke()
    # Assert
    assert (runtime.calls, "Start your workspace first" in str(told.value)) == (
        [],
        True,
    )


def test_the_program_runs_in_the_authors_workspace(runtime):
    # Arrange
    runtime.invoke()
    # Act
    argv = runtime.calls[0]["argv"]
    # Assert
    assert argv[:3] == ["srun", "--overlap", "--jobid=123"]


def test_the_program_of_somebody_else_does_not_run(runtime):
    # Arrange
    runtime.install.source_owner = "somebody-else"
    # Act
    with pytest.raises(PermissionError):
        runtime.invoke()
    # Assert
    assert runtime.calls == []


def test_an_app_without_a_program_needs_no_workspace(runtime):
    # Arrange
    (runtime.project / "views.py").unlink()
    runtime.allocation = []
    # Act
    values = runtime.invoke()
    # Assert
    assert (values, runtime.calls) == ({}, [])


def test_the_program_of_a_starter_app_is_found_by_its_package(runtime):
    # Arrange
    package = runtime.project / "trial_logger_app"
    package.mkdir()
    # Act
    name = runtime.runner._function_name(runtime.install, runtime.project, package)
    # Assert
    assert name == "build_trial_logger_app_context"


def test_a_value_json_does_not_know_does_not_lose_the_others(tmp_path):
    # Arrange
    (tmp_path / "views.py").write_text(
        "import datetime\n"
        "def build_x_context(request, project):\n"
        "    return {'day': datetime.date(2026, 1, 2), 'project': project, 'n': 1}\n"
    )
    helper = tmp_path / SCRIPT.name
    helper.write_text(SCRIPT.read_text())
    keys = ("SCITEX_CURRENT_APP", "SCITEX_API_TOKEN", "SCITEX_API_URL")
    payload = {"function": "build_x_context", "project_id": 7, "project_slug": "p"}
    # Act
    done = subprocess.run(
        [sys.executable, "-B", str(helper)],
        input=json.dumps({"payload": payload, "app_env": dict.fromkeys(keys, "x")}),
        text=True,
        capture_output=True,
        timeout=20,
    )
    # Assert
    assert json.loads(done.stdout)["context"] == {
        "day": "2026-01-02",
        "project": {"id": 7, "slug": "p"},
        "n": 1,
    }
