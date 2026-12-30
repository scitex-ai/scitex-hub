"""Free storage is 16 GB and ENFORCED; platform-owned images never count; an
account over a lowered quota keeps read/delete, cannot grow, and gets a grace.

Real filesystem (a tmp BASE_DIR), real models, real gate — no mocks.
"""

from __future__ import annotations

import json
import os
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.http import HttpResponse
from django.test import RequestFactory
from django.utils import timezone

pytestmark = pytest.mark.django_db


@pytest.fixture
def root(user, settings, tmp_path):
    """The user's workspace root ``data/users/<username>/`` under a tmp BASE_DIR."""
    settings.BASE_DIR = tmp_path
    path = tmp_path / "data" / "users" / user.username
    (path / "proj" / "p1").mkdir(parents=True)
    return path


def _quota(user, **fields):
    from apps.workspace.console_app.models import UserQuota

    row, _ = UserQuota.objects.update_or_create(user=user, defaults=fields)
    return row


def _write(path, n):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * n)


# ------------------------------------------------------------------ the number


def test_the_default_free_storage_quota_is_16_gb():
    # Arrange
    from apps.infra.public_app.plan_facts import free_storage_gb
    from config.settings import quotas

    # Act
    configured = (quotas.STORAGE_QUOTAS["total_gb"], free_storage_gb())
    # Assert
    assert configured == (16, 16)


# ---------------------------------------------------------- what is measured


def test_files_in_projects_and_home_count(user, root):
    # Arrange
    from apps.infra.spend_app.services.storage_scan import user_storage_bytes

    _write(root / "proj" / "p1" / "data.bin", 1_000)
    _write(root / "notes" / "todo.txt", 200)
    # Act
    counted = user_storage_bytes(user)
    # Assert
    assert counted == 1_200


def test_an_organisation_s_account_owns_the_organisation_s_tree(settings, tmp_path):
    # Arrange: what its plan pays for is its projects, not data/users/<slug>
    from apps.infra.organizations_app.models import Organization
    from apps.infra.organizations_app.service_account import service_account_for
    from apps.infra.spend_app.services.storage_scan import user_storage_bytes

    settings.BASE_DIR = tmp_path
    org = Organization.objects.create(name="Lab", slug="storagelab")
    account = service_account_for(org)
    _write(tmp_path / "data" / "organizations" / org.slug / "proj" / "a" / "x", 700)
    _write(tmp_path / "data" / "users" / org.slug / "stray.bin", 50)
    # Act
    counted = user_storage_bytes(account)
    # Assert
    assert counted == 700


def test_a_symlink_to_a_shared_image_does_not_count(user, root, tmp_path):
    # Arrange
    from apps.infra.spend_app.services.storage_scan import user_storage_bytes

    shared = tmp_path / "images"
    _write(shared / "base.sif", 50_000)
    (root / "proj" / "p1" / "base.sif").symlink_to(shared / "base.sif")
    (root / "proj" / "p1" / "images").symlink_to(shared, target_is_directory=True)
    _write(root / "proj" / "p1" / "mine.txt", 10)
    # Act
    counted = user_storage_bytes(user)
    # Assert
    assert counted == 10


def test_the_platform_image_caches_do_not_count(user, root):
    # Arrange
    from apps.infra.spend_app.services.storage_scan import user_storage_bytes

    _write(root / ".singularity" / "cache" / "library" / "base.sif", 70_000)
    _write(root / ".apptainer" / "cache" / "oci-tmp" / "layer", 30_000)
    _write(root / ".singularity" / "remote.yaml", 5)
    # Act
    counted = user_storage_bytes(user)
    # Assert
    assert counted == 5


def test_a_hard_linked_file_counts_once(user, root):
    # Arrange
    from apps.infra.spend_app.services.storage_scan import user_storage_bytes

    first = root / "proj" / "p1" / "a.bin"
    _write(first, 4_000)
    os.link(first, root / "proj" / "p1" / "b.bin")
    # Act
    counted = user_storage_bytes(user)
    # Assert
    assert counted == 4_000


def test_the_quota_meter_and_the_profile_page_read_the_same_figure(user, root):
    # Arrange
    from apps.infra.accounts_app.views.profile_views import calculate_storage_usage
    from apps.infra.spend_app.services import usage

    _write(root / "proj" / "p1" / "data.bin", 3_000)
    _write(root / "home.txt", 7)
    # Act
    figures = (usage._scan_storage_bytes(user), calculate_storage_usage(user))
    # Assert
    assert figures == (3_007, 3_007)


# ------------------------------------------------------------ the enforcement


def test_a_write_that_would_cross_the_quota_is_refused(user, root):
    # Arrange
    from apps.infra.spend_app.services import gate

    _quota(user, storage_total_gb=1, storage_file_upload_mb=2048)
    # Act
    call = lambda: gate.check_storage_quota(  # noqa: E731
        user, incoming_sizes=[gate.GIB + 1]
    )
    # Assert
    with pytest.raises(gate.Refused, match="exceed your 1 GB storage quota"):
        call()


def test_an_account_over_its_quota_cannot_grow_even_by_an_empty_write(user, root):
    # Arrange
    from apps.infra.spend_app.services import gate

    _quota(user, storage_total_gb=0)
    _write(root / "proj" / "p1" / "data.bin", 10)
    # Act
    call = lambda: gate.check_storage_quota(user, incoming_sizes=[])  # noqa: E731
    # Assert
    with pytest.raises(gate.Refused, match="Nothing is deleted automatically"):
        call()


def test_a_json_save_counts_its_body_against_the_quota(user, root):
    # Arrange
    from apps.infra.spend_app.decorators import storage_write

    _quota(user, storage_total_gb=0)
    request = RequestFactory().post(
        "/api/files/save",
        data=json.dumps({"path": "a.txt", "content": "hello"}),
        content_type="application/json",
    )
    request.user = user
    # Act
    response = storage_write(lambda r: HttpResponse("written"))(request)
    # Assert
    assert (response.status_code, json.loads(response.content)["error"]) == (
        403,
        "quota_exceeded",
    )


def test_reads_and_deletes_are_not_gated_when_over_quota(user, root):
    # Arrange
    from apps.infra.spend_app.decorators import storage_write

    _quota(user, storage_total_gb=0)
    _write(root / "proj" / "p1" / "data.bin", 10)
    view = storage_write(lambda r: HttpResponse("ok"))
    requests = [RequestFactory().get("/api/files/x"), RequestFactory().delete("/x")]
    for request in requests:
        request.user = user
    # Act
    codes = [view(request).status_code for request in requests]
    # Assert
    assert codes == [200, 200]


def test_a_new_project_is_refused_when_over_quota(user, root):
    # Arrange
    from apps.infra.spend_app.services import gate

    _quota(user, storage_total_gb=0)
    _write(root / "proj" / "p1" / "data.bin", 10)
    # Act
    call = lambda: gate.require_new_project(user)  # noqa: E731
    # Assert
    with pytest.raises(gate.Refused, match="over its 0 GB quota"):
        call()


def test_the_hub_api_refuses_a_new_project_when_over_quota(user, root, client):
    # Arrange
    from apps.infra.accounts_app.models.api_key import APIKey
    from apps.infra.project_app.models import Project

    _quota(user, storage_total_gb=0)
    _write(root / "proj" / "p1" / "data.bin", 10)
    _r, raw = APIKey.create_key(user, "w", scopes=["hub:projects:write"])
    # Act
    response = client.post(
        "/api/v1/hub/projects",
        json.dumps({"name": "over-quota"}),
        content_type="application/json",
        HTTP_IDEMPOTENCY_KEY="k-1",
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )
    # Assert
    assert (
        response.status_code >= 400,
        Project.objects.filter(owner=user, name="over-quota").exists(),
    ) == (True, False)


def test_creating_an_app_project_is_refused_past_the_project_quota(user, root):
    # Arrange
    from apps.workspace.apps_app.services.app_create import (
        STARTERS_BY_KEY,
        AppCreateError,
        create_app_project,
    )

    _quota(user, max_projects=0)
    starter = next(iter(STARTERS_BY_KEY))
    # Act
    call = lambda: create_app_project(user, "my app", "", starter)  # noqa: E731
    # Assert
    with pytest.raises(AppCreateError, match="at most 0 projects"):
        call()


# ---------------------------------------------------------------- the grace


def test_a_grandfathered_allowance_applies_until_the_grace_ends(user, root):
    # Arrange
    from apps.infra.spend_app.services import gate

    _write(root / "proj" / "p1" / "data.bin", 10)
    _quota(
        user,
        storage_total_gb=0,
        storage_grandfathered_gb=1,
        storage_grace_until=timezone.now() + timedelta(days=1),
    )
    # Act
    gate.check_storage_quota(user, incoming_sizes=[100])
    _quota(user, storage_grace_until=timezone.now() - timedelta(seconds=1))
    from django.core.cache import cache

    cache.clear()
    expired = lambda: gate.check_storage_quota(user, incoming_sizes=[100])  # noqa: E731
    # Assert
    with pytest.raises(gate.Refused):
        expired()


def test_grandfather_storage_dry_run_writes_nothing_and_names_no_one(user, root):
    # Arrange
    from apps.workspace.console_app.models import UserQuota

    _quota(user, storage_total_gb=0)
    _write(root / "proj" / "p1" / "data.bin", 10)
    out = StringIO()
    # Act
    call_command("grandfather_storage", stdout=out)
    row = UserQuota.objects.get(user=user)
    # Assert
    assert (
        "over quota (no grace yet): 1" in out.getvalue(),
        user.username in out.getvalue(),
        row.storage_grandfathered_gb,
        row.storage_grace_until,
    ) == (True, False, None, None)


def test_grandfather_storage_apply_keeps_the_current_size_for_the_grace(user, root):
    # Arrange
    from apps.infra.spend_app.services import gate
    from apps.workspace.console_app.models import UserQuota

    _quota(user, storage_total_gb=0)
    _write(root / "proj" / "p1" / "data.bin", 10)
    # Act
    call_command("grandfather_storage", "--apply", "--days", "30", stdout=StringIO())
    row = UserQuota.objects.get(user=user)
    gate.check_storage_quota(user, incoming_sizes=[100])  # not refused
    # Assert
    assert (
        row.storage_grandfathered_gb,
        timedelta(days=29) < row.storage_grace_until - timezone.now(),
        (root / "proj" / "p1" / "data.bin").exists(),
    ) == (1, True, True)


# ---------------------------------------------------------------- the banner


def test_the_banner_explains_the_grace(user, root):
    # Arrange
    from apps.infra.spend_app.context_processors import spend_banner

    _quota(
        user,
        storage_grandfathered_gb=40,
        storage_grace_until=timezone.now() + timedelta(days=10),
    )
    request = RequestFactory().get("/")
    request.user = user
    # Act
    banner = spend_banner(request)["storage_banner"]
    # Assert
    assert (banner["kind"], banner["plan_gb"], banner["grandfathered_gb"]) == (
        "grace",
        16,
        40,
    )


def test_the_banner_shows_over_quota_from_the_last_scan(user, root):
    # Arrange
    from apps.infra.spend_app.context_processors import spend_banner
    from apps.infra.spend_app.services import usage

    _quota(user, storage_total_gb=0)
    _write(root / "proj" / "p1" / "data.bin", 10)
    usage._scan_storage_bytes(user)
    request = RequestFactory().get("/")
    request.user = user
    # Act
    banner = spend_banner(request)["storage_banner"]
    # Assert
    assert (banner["kind"], banner["quota_gb"]) == ("over", 0)


def test_the_banner_renders_read_and_delete_wording(user, root, client):
    # Arrange
    _quota(user, storage_total_gb=0)
    _write(root / "proj" / "p1" / "data.bin", 10)
    from apps.infra.spend_app.services import usage

    usage._scan_storage_bytes(user)
    client.force_login(user)
    # Act
    html = client.get("/accounts/settings/spend/").content.decode()
    # Assert
    assert 'data-storage-banner="over"' in html and "Nothing is deleted" in html
