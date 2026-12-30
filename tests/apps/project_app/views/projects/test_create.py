#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Creating a project from /new/, end to end, for EVERY tab the page offers.

Nothing here is simulated: a real Gitea (scripts/testing/start_test_gitea.sh),
the real template packages (scitex-template, scitex-writer) and the real view.
The "Recommended" template failed for every new user for a week (hub#1273)
while unit tests of each piece stayed green, because no test ever created a
project the way a user does. These do.

Without a Gitea token the module skips — the main pytest job runs without a
Gitea server on purpose. The dedicated workflow
(project-create-every-template.yml) sets SCITEX_HUB_REQUIRE_LIVE_GITEA=1, which
turns that skip into a failure so the job cannot pass by not running.
"""

from __future__ import annotations

import os
import re
import subprocess
import uuid
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import User

from apps.infra.project_app.models import Project
from apps.infra.project_app.views.projects.create_helpers import (
    LOCAL_CREATION_TABS,
)

pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.integration]

# What each offered tab must leave in the working tree, beyond the common
# checks (git repository, everything committed and pushed). One path per tab
# is enough to prove the tab's own scaffold landed, not just Gitea's README.
SCAFFOLD_MARKERS = {
    "minimal": ".scitex/writer/01_manuscript",
    "full": ".scitex/template/MANIFEST.yaml",
    "app": "pyproject.toml",
    "blank": "README.md",
}


def _live_gitea_or_skip():
    if getattr(settings, "GITEA_TOKEN", ""):
        return
    reason = (
        "no Gitea token (SCITEX_HUB_GITEA_TOKEN_DEV); start one with "
        "scripts/testing/start_test_gitea.sh"
    )
    if os.environ.get("SCITEX_HUB_REQUIRE_LIVE_GITEA") == "1":
        pytest.fail(reason)
    pytest.skip(reason)


@pytest.fixture
def new_user(client, settings, tmp_path):
    """A fresh, non-staff account signed in, with its own data root."""
    _live_gitea_or_skip()
    settings.BASE_DIR = tmp_path
    username = f"new{uuid.uuid4().hex[:10]}"
    user = User.objects.create_user(
        username, email=f"{username}@example.invalid", password="pw-1234567890"
    )
    client.force_login(user)
    yield user
    for project in Project.objects.filter(owner=user):
        project.delete()  # post_delete removes the Gitea repository


def _project_dir(user, slug) -> Path:
    return Path(settings.BASE_DIR) / "data" / "users" / user.username / "proj" / slug


def _git(root, *args) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    ).stdout.strip()


def _gitea_branch_sha(owner, repo, branch="main"):
    from apps.infra.gitea_app.api_client import GiteaClient

    data = (
        GiteaClient()._request("GET", f"/repos/{owner}/{repo}/branches/{branch}").json()
    )
    return data["commit"]["id"]


def _form_for(tab, name):
    init_type, template_type = LOCAL_CREATION_TABS[tab]
    return {
        "name": name,
        "description": f"Created from the {tab} tab",
        "init_type": init_type,
        "template_type": template_type,
        "project_type": "local",
        "visibility": "private",
    }


def test_every_offered_local_tab_is_covered(client, new_user):
    # Arrange
    offered = set(
        re.findall(r'data-tab="([a-z]+)"', client.get("/new/").content.decode())
    )

    # Act
    local_tabs = offered - {"import", "remote"}  # need an outside URL / host

    # Assert
    assert local_tabs == set(LOCAL_CREATION_TABS) == set(SCAFFOLD_MARKERS)


@pytest.mark.parametrize("tab", sorted(LOCAL_CREATION_TABS))
def test_creating_from_each_tab_opens_the_project(client, new_user, tab):
    # Arrange
    name = f"first-{tab}-project" + ("-app" if tab == "app" else "")

    # Act
    response = client.post("/new/", _form_for(tab, name))

    # Assert
    project = Project.objects.filter(owner=new_user, name=name).first()
    root = _project_dir(new_user, project.slug) if project else None
    assert (
        response.status_code,
        response.get("Location"),
        (root / SCAFFOLD_MARKERS[tab]).exists() if root else None,
        _git(root, "status", "--porcelain") if root else None,
        (
            (
                _git(root, "rev-parse", "HEAD")
                == _gitea_branch_sha(new_user.username, project.slug)
            )
            if root
            else None
        ),
        (
            client.get(f"/{new_user.username}/{project.slug}/").status_code
            if project
            else None
        ),
    ) == (
        302,
        f"/{new_user.username}/{project.slug if project else '?'}/get-started/",
        True,
        "",
        True,
        200,
    )


@pytest.mark.guards(
    defect="FigRecipe said 'No figures yet' in a Recommended project that ships one"
)
def test_recommended_project_sample_figure_is_listed_by_figrecipe(client, new_user):
    # Arrange: the Recommended tab seeds figures/sample_plot.yaml.
    client.post("/new/", _form_for("minimal", "figure-project"))
    project = Project.objects.filter(owner=new_user, name="figure-project").first()
    scope = f"{new_user.username}/{project.slug}" if project else "?"

    # Act: what the FigRecipe editor reads to offer the project's figures.
    response = client.get("/apps/figrecipe/api/files", {"project": scope})

    # Assert
    files = response.json().get("files", []) if response.status_code == 200 else []
    assert (
        response.status_code,
        "figures/sample_plot.yaml" in [f["path"] for f in files],
    ) == (200, True)


def test_recommended_project_is_shared_by_writer_figrecipe_and_live_paper(
    client, new_user
):
    # Arrange: use the same local onboarding flow as a signed-in user.
    from matplotlib.figure import Figure

    from apps.infra.project_app.services.writer_workspace_layout import (
        get_compiled_pdf_path,
    )

    creation = client.post("/new/", _form_for("minimal", "shared-editor-project"))
    project = Project.objects.get(owner=new_user, slug="shared-editor-project")
    root = _project_dir(new_user, project.slug)
    scope = f"{new_user.username}/{project.slug}"
    pdf = get_compiled_pdf_path(root)
    # This test checks project routing. Supply a PDF at Writer's output path
    # so the project-creation workflow can run without a TeX installation.
    figure = Figure(figsize=(3, 2))
    figure.text(0.1, 0.5, "Synthetic shared project")
    figure.savefig(pdf)

    # Act
    writer = client.get(
        "/apps/writer/v2/api/file",
        {"project": scope, "path": "01_manuscript/manuscript.tex"},
    )
    figrecipe = client.get(
        "/apps/figrecipe/api/file-content/figures/sample_plot.yaml", {"project": scope}
    )
    viewer = client.get("/apps/live-paper/", {"project": scope})
    live_paper = client.get("/apps/live-paper/api/pdf", {"project": scope})

    # Assert: the remote commit matches the local project and the three apps
    # serve the relevant file from that project's own working tree.
    assert (
        creation.status_code,
        _git(root, "rev-parse", "HEAD"),
        writer.status_code,
        writer.json().get("content") if writer.status_code == 200 else None,
        figrecipe.status_code,
        figrecipe.json().get("content") if figrecipe.status_code == 200 else None,
        viewer.status_code,
        live_paper.status_code,
        b"".join(live_paper.streaming_content) if live_paper.streaming else None,
    ) == (
        302,
        _gitea_branch_sha(new_user.username, project.slug),
        200,
        pdf.with_suffix(".tex").read_text(encoding="utf-8"),
        200,
        (root / "figures" / "sample_plot.yaml").read_text(encoding="utf-8"),
        200,
        200,
        pdf.read_bytes(),
    )


@pytest.mark.guards(
    defect="a failed creation deleted the row but left the folder and lost the form"
)
def test_failed_creation_leaves_nothing_and_keeps_the_form(client, new_user, settings):
    # Arrange: a Writer template branch that does not exist makes the real
    # template step fail after Gitea has created and cloned the repository.
    settings.SCITEX_WRITER_TEMPLATE_BRANCH = "no-such-branch-hub-1273"
    form = _form_for("minimal", "doomed-project")

    # Act
    response = client.post("/new/", form)

    # Assert
    html = response.content.decode()
    assert (
        response.status_code,
        Project.objects.filter(owner=new_user).count(),
        _project_dir(new_user, "doomed-project").exists(),
        'value="doomed-project"' in html,
        form["description"] in html,
        "Nothing was kept" in html,
    ) == (200, 0, False, True, True, True)


@pytest.mark.guards(
    defect="a leftover folder made the retry with the same name fail silently"
)
def test_leftover_folder_is_reported_and_reconciled(client, new_user):
    # Arrange: what an earlier failed attempt used to leave behind.
    leftover = _project_dir(new_user, "retry-project")
    leftover.mkdir(parents=True)
    _git(leftover, "init", "-q", "-b", "main")
    (leftover / "README.md").write_text("half-created\n")

    # Act
    check = client.get("/api/project/check-name/", {"name": "retry-project"}).json()
    response = client.post("/new/", _form_for("blank", "retry-project"))

    # Assert
    project = Project.objects.filter(owner=new_user, name="retry-project").first()
    quarantine = leftover.parent.parent / ".project-leftovers"
    assert (
        check["available"],
        check.get("leftover"),
        response.status_code,
        project is not None and project.slug,
        _git(leftover, "status", "--porcelain"),
        len(list(quarantine.glob("retry-project-*"))),
    ) == (True, True, 302, "retry-project", "", 1)


@pytest.mark.guards(
    defect="a Gitea timeout left a Recommended project with no repository, kept"
)
def test_a_project_whose_repository_was_not_created_is_not_kept(
    client, new_user, settings
):
    # Arrange: a configured Gitea that does not answer (discard port), as a
    # Gitea that times out does on a loaded host.
    settings.GITEA_URL = "http://127.0.0.1:9"
    settings.GITEA_API_URL = "http://127.0.0.1:9/api/v1"
    form = _form_for("minimal", "no-repo-project")

    # Act
    response = client.post("/new/", form)

    # Assert
    html = response.content.decode()
    assert (
        response.status_code,
        Project.objects.filter(owner=new_user).count(),
        _project_dir(new_user, "no-repo-project").exists(),
        "repository could not be created" in html,
        'value="no-repo-project"' in html,
    ) == (200, 0, False, True, True)
