"""The Hub with an app that makes things, for the "Start over" tests.

A real app (``start_over_test_api``) installed beside the Hub for the test, a real
project with a real Git repository, and the calls the dialog makes.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client, override_settings

from apps.infra.project_app.models import Project
from apps.infra.project_app.services import start_over
from tests.apps.hub_api.start_over_test_api import PACKAGE
from tests.apps.hub_api.test_project_reset import git, write

START = "/api/v1/hub/projects/start-over"
KEPT = "/api/v1/hub/start-overs"
HANDLE = "so-owner/lab"
ARTICLE = ".scitex/maker/articles/1/article.md"


@pytest.fixture
def hub(tmp_path):
    """The Hub with ``maker-demo`` installed and the feature on; its data folder."""
    site = tmp_path / "site"
    dist = site / "scitex_maker_demo-0.1.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: scitex-maker-demo\nVersion: 0.1\n"
    )
    (dist / "entry_points.txt").write_text(
        f"[scitex.apis]\n{PACKAGE} = tests.apps.hub_api.start_over_test_api:PLUGIN\n"
    )
    sys.path.insert(0, str(site))
    importlib.invalidate_caches()
    start_over.app_made.cache_clear()
    with override_settings(
        BASE_DIR=tmp_path,
        SCITEX_HUB_PROJECT_START_OVER_ENABLED=True,
        SCITEX_API_ENABLED_OPERATIONS=(
            *settings.SCITEX_API_ENABLED_OPERATIONS,
            f"{PACKAGE}.articles.count",
        ),
    ):
        yield tmp_path / "data" / "users"
    sys.path.remove(str(site))
    importlib.invalidate_caches()
    start_over.app_made.cache_clear()


@pytest.fixture
def owner(hub):
    return User.objects.create_user("so-owner")


@pytest.fixture
def project(owner):
    return Project.objects.create(name="lab", slug="lab", owner=owner)


@pytest.fixture
def root(hub, project):
    """A project with sources, tracked and untracked made things, and more."""
    root = hub / "so-owner" / "proj" / "lab"
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q", "-b", "main")
    write(root, "README.md", "# lab\n")
    write(root, "data/forms.csv", "a,b\n")
    write(root, ARTICLE, "corrected by hand\n")
    write(root, "report/index.html", "<p>report</p>")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "Work")
    write(root, ".scitex/maker/runs/r1/out.json", "{}")
    write(root, ".scitex/maker/runs/scanned/scans/1.pdf", "%PDF")
    write(root, ".scitex/maker/published/1/index.html", "<p>public</p>")
    write(root, ".scitex/maker/notes.txt", "not declared")
    write(root, ".scitex/grades.yaml", "grades: []\n")
    return root


@pytest.fixture
def client(owner):
    client = Client()
    client.force_login(owner)
    return client


def post(client, url, **body):
    return client.post(
        url,
        json.dumps({"project": HANDLE, **body}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY=os.urandom(8).hex(),
    )


def start(client, **body):
    return post(client, START, confirm=HANDLE, **body)


def files(root: Path) -> list[str]:
    return sorted(
        str(p.relative_to(root))
        for p in root.rglob("*")
        if ".git" not in p.relative_to(root).parts and (p.is_symlink() or p.is_file())
    )


def restore(client):
    run = client.get(KEPT, {"project": HANDLE}).json()["data"][0]["id"]
    return post(client, f"{KEPT}/{run}/restore")
