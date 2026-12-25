#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/config/test_workflow_runner_routing.py
"""Fork-authored pull requests never execute on our self-hosted runners.

Organization CPU jobs use shared authorization with explicit registered
runner destinations. Other native jobs retain explicit fork routing. Any job
that checks out pull-request code on persistent hardware must send forks to
hosted CI and refuse before checkout if a fork still lands self-hosted.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
FORK_PREDICATE = "github.event.pull_request.head.repo.full_name != github.repository"
REQUIRED_CONTEXTS_KEPT = {
    (
        "pytest-matrix-on-ubuntu-py3-11-3-12-3-13.yml",
        "suite",
    ): "pytest-matrix-on-ubuntu-py${{ matrix.python-version }}",
    (
        "cli-import-smoke-on-ubuntu-latest.yml",
        "cli-import-smoke",
    ): "cli-import-smoke-on-ubuntu-latest",
    # No `name:`, so the required context is the job key, "audit".
    ("scitex-hub-quality-audit-on-ubuntu-latest.yml", "audit"): None,
}


def _load(path: Path) -> dict:
    return yaml.safe_load(path.read_text())


def _triggers(workflow: dict) -> dict:
    # PyYAML reads the bare key `on` as boolean True.
    on = workflow.get("on", workflow.get(True)) or {}
    return on if isinstance(on, dict) else dict.fromkeys(on)


LIGHT_PREFIX, LIGHT_SUFFIX = "${{ vars.CI_LIGHT_RUNS_ON || '", "' }}"


def _requested_pool(requested) -> str | None:
    """The literal native label set admission is asked for.

    Either the literal itself, or the light form
    `${{ vars.CI_LIGHT_RUNS_ON || '<literal>' }}`. A hosted value of the
    variable comes back from admission with native_authorized=false, so the
    job's runs-on then selects ubuntu-latest; the literal stays the only
    self-hosted destination the job can name.
    """
    if not isinstance(requested, str):
        return None
    if requested.startswith(LIGHT_PREFIX) and requested.endswith(LIGHT_SUFFIX):
        return requested[len(LIGHT_PREFIX) : -len(LIGHT_SUFFIX)]
    return requested


def _shared_admission_routes_forks(filename: str, job: dict) -> bool:
    """Admit only the shared authorization gate with explicit destinations."""
    workflow = _load(WORKFLOWS / filename)
    admission = workflow["jobs"].get("runner-admission") or {}
    requested = (admission.get("with") or {}).get("runs_on")
    if admission != {
        "uses": "scitex-ai/.github/.github/workflows/runner-admission.yml@main",
        "permissions": {},
        "with": {"runs_on": requested},
    } or "runner-admission" not in (
        [job.get("needs")]
        if isinstance(job.get("needs"), str)
        else (job.get("needs") or [])
    ):
        return False
    try:
        native = json.dumps(
            {"group": "Organization", "labels": json.loads(_requested_pool(requested))},
            separators=(",", ":"),
        )
    except (TypeError, ValueError):
        return False
    expected = (
        "${{ needs.runner-admission.outputs.native_authorized == 'true' "
        f"&& fromJSON('{native}') || fromJSON('[\"ubuntu-latest\"]') "
        "}}"
    )
    return " ".join(str(job["runs-on"]).split()) == expected


def _self_hosted_pr_jobs():
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        workflow = _load(path)
        if "pull_request" not in _triggers(workflow):
            continue
        for key, job in (workflow.get("jobs") or {}).items():
            runs_on = str(job.get("runs-on", ""))
            steps = job.get("steps") or []
            checks_out = any(
                "actions/checkout" in str(step.get("uses", "")) for step in steps
            )
            if ("self-hosted" in runs_on or "scitex-docker" in runs_on) and checks_out:
                yield pytest.param(path.name, key, job, id=f"{path.name}::{key}")


SELF_HOSTED_PR_JOBS = list(_self_hosted_pr_jobs())


def test_the_scan_found_the_routed_jobs():
    # Arrange
    jobs = SELF_HOSTED_PR_JOBS
    # Act
    count = len(jobs)
    # Assert
    assert count >= 5, f"only {count} self-hosted PR jobs found; the scan is vacuous"


@pytest.mark.parametrize("filename,key,job", SELF_HOSTED_PR_JOBS)
def test_fork_prs_are_routed_to_hosted(filename, key, job):
    # Arrange
    runs_on = str(job["runs-on"])
    # Act
    routes_forks = (
        FORK_PREDICATE in runs_on and "ubuntu-latest" in runs_on
    ) or _shared_admission_routes_forks(filename, job)
    # Assert
    assert routes_forks, (
        f"{filename}::{key} checks out PR code on a self-hosted runner without "
        "sending fork PRs to ubuntu-latest in runs-on."
    )


@pytest.mark.parametrize("filename,key,job", SELF_HOSTED_PR_JOBS)
def test_fork_guard_is_the_first_step(filename, key, job):
    # Arrange
    first = job["steps"][0]
    # Act
    guard_if = str(first.get("if", ""))
    # Assert
    assert (
        FORK_PREDICATE in guard_if and "runner.environment == 'self-hosted'" in guard_if
    ), f"{filename}::{key} must refuse fork code on self-hosted before checkout."


DOCKER_JOBS = [
    p for p in SELF_HOSTED_PR_JOBS if "scitex-docker" in str(p.values[2]["runs-on"])
]


def test_the_docker_scan_found_the_suites():
    # Arrange
    jobs = DOCKER_JOBS
    # Act
    count = len(jobs)
    # Assert
    assert count >= 3, f"only {count} scitex-docker jobs found; the scan is vacuous"


@pytest.mark.parametrize("filename,key,job", DOCKER_JOBS)
def test_docker_jobs_run_in_a_non_root_job_container(filename, key, job):
    # Arrange
    container = job.get("container") or {}
    # Act
    image, options = str(container.get("image", "")), str(container.get("options", ""))
    # Assert
    assert "buildpack-deps" in image and "--user 1000:1000" in options, (
        f"{filename}::{key} runs on a persistent scitex-docker host outside a "
        "non-root job container, so the suite can read the runner user's $HOME."
    )


@pytest.mark.parametrize("filename,key", sorted(REQUIRED_CONTEXTS_KEPT))
def test_required_check_job_names_are_unchanged(filename, key):
    # Arrange
    job = _load(WORKFLOWS / filename)["jobs"][key]
    # Act
    name = job.get("name")
    # Assert
    assert name == REQUIRED_CONTEXTS_KEPT[(filename, key)], (
        f"{filename}::{key} name changed to {name!r}; branch protection requires "
        "the check context by this exact name."
    )


# EOF


def test_cli_smoke_uses_shared_authorization_and_explicit_destinations():
    # Arrange
    jobs = _load(WORKFLOWS / "cli-import-smoke-on-ubuntu-latest.yml")["jobs"]
    job = jobs["cli-import-smoke"]
    expected = """${{
        needs.runner-admission.outputs.native_authorized == 'true'
        && fromJSON('{"group":"Organization","labels":["self-hosted","Linux","X64","scitex-org-cpu"]}')
        || fromJSON('["ubuntu-latest"]')
    }}"""
    # Act
    selected = (job.get("needs"), " ".join(job["runs-on"].split()))
    # Assert
    assert selected == ("runner-admission", " ".join(expected.split()))


def test_cli_smoke_requests_the_light_variable_then_the_organization_cpu_pool():
    # Arrange
    jobs = _load(WORKFLOWS / "cli-import-smoke-on-ubuntu-latest.yml")["jobs"]
    # Act
    admission = jobs.get("runner-admission")
    # Assert
    assert admission == {
        "uses": "scitex-ai/.github/.github/workflows/runner-admission.yml@main",
        "permissions": {},
        "with": {
            "runs_on": LIGHT_PREFIX
            + '["self-hosted","Linux","X64","scitex-org-cpu"]'
            + LIGHT_SUFFIX
        },
    }


# Light, public, secret-free workflows (card
# ci-hosted-split-for-public-light-legs-20261129). Their shared admission asks
# for CI_LIGHT_RUNS_ON first. Workflows that need postgres, docker, secrets or
# host resources must not.
LIGHT_WORKFLOWS = {
    "check-absolute-symlinks.yml",
    "check-command-v-args.yml",
    "cli-import-smoke-on-ubuntu-latest.yml",
    "codeql-analysis.yml",
    "rtd-sphinx-build-on-ubuntu-latest.yml",
    "scitex-hub-quality-audit-on-ubuntu-latest.yml",
    "tests.yml",
}


def test_only_light_workflows_request_the_light_variable():
    # Arrange
    readers = set()
    # Act
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        admission = (_load(path).get("jobs") or {}).get("runner-admission") or {}
        if "CI_LIGHT_RUNS_ON" in str(admission.get("with") or {}):
            readers.add(path.name)
    # Assert
    assert readers == LIGHT_WORKFLOWS


def test_light_admission_falls_back_to_the_organization_cpu_pool():
    # Arrange
    fallbacks = set()
    # Act
    for name in sorted(LIGHT_WORKFLOWS):
        requested = _load(WORKFLOWS / name)["jobs"]["runner-admission"]["with"][
            "runs_on"
        ]
        fallbacks.add(_requested_pool(requested))
    # Assert
    assert fallbacks == {'["self-hosted","Linux","X64","scitex-org-cpu"]'}


def test_postgres_jobs_in_the_light_workflow_do_not_take_the_admission_verdict():
    # Arrange
    jobs = _load(WORKFLOWS / "tests.yml")["jobs"]
    # Act
    readers = {
        key
        for key in ("terminal-tests", "security-regression")
        if "runner-admission" in str(jobs[key].get("runs-on", ""))
    }
    # Assert
    assert readers == set()


def test_cli_smoke_keeps_its_fork_refusal_before_checkout():
    # Arrange
    jobs = _load(WORKFLOWS / "cli-import-smoke-on-ubuntu-latest.yml")["jobs"]
    # Act
    first = jobs["cli-import-smoke"]["steps"][0]
    # Assert
    assert (FORK_PREDICATE in first.get("if", "")) and (
        "runner.environment == 'self-hosted'" in first["if"]
    )


@pytest.mark.parametrize(
    "change",
    ["wrong-provider", "missing-dependency", "broad-authorization", "unguarded"],
)
def test_shared_admission_contract_rejects_bypasses(tmp_path, change):
    # Arrange
    workflow = _load(WORKFLOWS / "cli-import-smoke-on-ubuntu-latest.yml")
    job = workflow["jobs"]["cli-import-smoke"]
    if change == "wrong-provider":
        workflow["jobs"]["runner-admission"]["uses"] = "outsider/repo/workflow@main"
    elif change == "missing-dependency":
        job.pop("needs")
    elif change == "broad-authorization":
        job["runs-on"] = job["runs-on"].replace("== 'true'", "!= 'false'")
    else:
        job["runs-on"] = ["self-hosted", "Linux", "X64", "scitex-org-cpu"]
    path = tmp_path / "workflow.yml"
    path.write_text(yaml.safe_dump(workflow))
    # Act
    routed = _shared_admission_routes_forks(str(path), job)
    # Assert
    assert not routed


def test_workflows_do_not_request_the_legacy_cpu_pool():
    # Arrange
    legacy = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        workflow = _load(path)
        for key, job in (workflow.get("jobs") or {}).items():
            if "scitex-local-cpu" in str(job.get("runs-on", "")):
                legacy.append(f"{path.name}::{key}")
    # Act
    remaining = len(legacy)
    # Assert
    assert remaining == 0, legacy


def _organization_cpu_jobs():
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        workflow = _load(path)
        for key, job in (workflow.get("jobs") or {}).items():
            if "scitex-org-cpu" in str(job.get("runs-on", "")):
                yield pytest.param(path.name, key, job, id=f"{path.name}::{key}")


@pytest.mark.parametrize("filename,key,job", list(_organization_cpu_jobs()))
def test_organization_cpu_jobs_depend_on_exact_shared_authorization(filename, key, job):
    # Arrange
    candidate = job
    # Act
    admitted = _shared_admission_routes_forks(filename, candidate)
    # Assert
    assert admitted, f"{filename}::{key} bypasses shared authorization"


JOB_HOME_ACTION = "scitex-ai/.github/.github/actions/job-home@main"
NATIVE_PR_JOBS = [p for p in SELF_HOSTED_PR_JOBS if "container" not in p.values[2]]


def test_the_native_scan_found_the_host_jobs():
    # Arrange
    jobs = NATIVE_PR_JOBS
    # Act
    count = len(jobs)
    # Assert
    assert count >= 5, f"only {count} native self-hosted PR jobs found"


@pytest.mark.parametrize("filename,key,job", NATIVE_PR_JOBS)
def test_native_jobs_use_a_job_owned_home_before_checkout(filename, key, job):
    """Jobs on the host (no job container) must not run with the runner
    account's real HOME: it holds the operator's live ~/.scitex state."""
    # Arrange
    uses = [str(step.get("uses", "")) for step in job["steps"]]
    checkout = next(i for i, u in enumerate(uses) if u.startswith("actions/checkout"))
    # Act
    position = uses.index(JOB_HOME_ACTION) if JOB_HOME_ACTION in uses else None
    # Assert
    assert position is not None and 0 < position < checkout, (
        f"{filename}::{key} must use {JOB_HOME_ACTION} after the fork guard "
        "and before checkout."
    )


SUITE = "pytest-matrix-on-ubuntu-py3-11-3-12-3-13.yml"
CHECKS_VARIABLE = "vars.CI_CHECKS_RUNS_ON"


@pytest.mark.parametrize("job", ["test", "prod-runtime-mail"])
def test_a_fork_never_follows_the_variable_of_the_suite(job):
    # Arrange
    runs_on = " ".join(_load(WORKFLOWS / SUITE)["jobs"][job]["runs-on"].split())
    # Act
    before_the_variable = runs_on.split(CHECKS_VARIABLE)[0]
    # Assert
    assert f"{FORK_PREDICATE}) && fromJSON('[\"ubuntu-latest\"]')" in (
        before_the_variable
    )


@pytest.mark.parametrize("job", ["test", "prod-runtime-mail"])
def test_the_suite_leaves_its_container_only_for_githubs_machines(job):
    # Arrange
    image = _load(WORKFLOWS / SUITE)["jobs"][job]["container"]["image"]
    # Act
    condition = " ".join(image.split())
    # Assert
    assert (
        f"contains({CHECKS_VARIABLE} || 'ubuntu-latest', 'ubuntu-latest')" in condition
    )


def test_no_condition_chooses_an_empty_text():
    """An empty text counts as false, so ``x && '' || y`` is always y."""
    # Arrange
    texts = {path.name: path.read_text() for path in WORKFLOWS.glob("*.y*ml")}
    # Act
    wrong = [name for name, text in texts.items() if "&& '' ||" in text]
    # Assert
    assert wrong == []
