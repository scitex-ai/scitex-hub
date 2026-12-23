"""Projects on disk and the small ClamAV server, for the tests of the file scan."""

from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.contrib.auth.models import User
from django.core.cache import cache

from apps.infra.project_app.models import Project
from tests.apps.project_app.services._fixtures.clamd import Clamd


@pytest.fixture
def clamd(settings):
    server = Clamd()
    settings.SCITEX_SECURITY_CLAMD = server.address
    yield server
    server.close()


@pytest.fixture
def owner(settings, tmp_path):
    settings.BASE_DIR = tmp_path
    cache.clear()
    return User.objects.create_user("scan-owner", "owner@example.org", "x")


def make_project(owner, name):
    """A project and its directory, empty."""
    row = Project.objects.create(name=name, slug=name, owner=owner)
    root = Path(django_settings.BASE_DIR) / f"data/users/{owner.username}/proj/{name}"
    root.mkdir(parents=True, exist_ok=True)
    for path in sorted(root.rglob("*"), reverse=True):
        path.rmdir() if path.is_dir() else path.unlink()
    return row, root


@pytest.fixture
def project(owner):
    return make_project(owner, "paper")[0]


@pytest.fixture
def root(owner, project):
    return Path(django_settings.BASE_DIR) / "data/users/scan-owner/proj/paper"


# EOF
