"""Authenticated, per-user installation and backend scoping for Agents."""

from __future__ import annotations

import json
from importlib.util import find_spec
from pathlib import Path

import pytest
from django.contrib.auth.models import User

from apps.workspace.apps_app.management.commands.seed_apps import ensure_builtin_modules
from apps.workspace.apps_app.models import AppsModule, ModuleInstallation
from tests.mfa_session import force_login_with_mfa

try:
    AGENTS_DJANGO_AVAILABLE = find_spec("scitex_agent_container._django") is not None
except ModuleNotFoundError:
    AGENTS_DJANGO_AVAILABLE = False

requires_agents_django = pytest.mark.skipif(
    not AGENTS_DJANGO_AVAILABLE,
    reason="scitex_agent_container._django is not installed",
)


class _Fleet:
    base_url = "http://listener"

    def list_all(self):
        return [
            {"name": "alice-local", "host": "local"},
            {"name": "bob-remote", "host": "bob.example"},
        ]

    def read_statuses(self, names):
        return {name: {} for name in names}


@pytest.mark.django_db
@requires_agents_django
def test_plain_user_can_install_agents_and_only_their_row_changes(client):
    alice = User.objects.create_user("agents-alice")
    bob = User.objects.create_user("agents-bob")
    ensure_builtin_modules()
    agents = AppsModule.objects.get(module_name="agent-container")

    client.force_login(alice)
    response = client.post("/apps/store/api/agent-container/install/")

    assert response.status_code == 200
    assert ModuleInstallation.objects.filter(user=alice, module=agents).exists()
    assert not ModuleInstallation.objects.filter(user=bob, module=agents).exists()


@pytest.mark.django_db
def test_anonymous_user_cannot_install_agents(client):
    ensure_builtin_modules()

    response = client.post("/apps/store/api/agent-container/install/")

    assert response.status_code == 302
    assert "/auth/login/" in response.url
    assert not ModuleInstallation.objects.filter(
        module__module_name="agent-container"
    ).exists()


@pytest.mark.django_db
def test_retired_cards_identity_cannot_be_installed_or_toggled(client):
    # The pre-rebrand todo catalog row is deliberately retired (migration
    # 0023); it must not return as a second Cards installation.
    user = User.objects.create_user("cards-retired-user")
    client.force_login(user)
    ensure_builtin_modules()

    install = client.post("/apps/store/api/todo/install/")
    toggle = client.post("/apps/store/api/todo/toggle/")

    observed = (
        (install.status_code, toggle.status_code),
        ModuleInstallation.objects.filter(
            user=user, module__module_name="todo"
        ).exists(),
        set(
            AppsModule.objects.filter(
                module_name__in=["todo", "scitex-cards"]
            ).values_list("module_name", flat=True)
        ),
    )
    assert observed == ((404, 404), False, {"scitex-cards"})


@pytest.mark.django_db
def test_coming_soon_module_cannot_be_installed_or_toggled(client):
    # A real unavailable catalog entry still exercises the 409 admission
    # guard; a removed historical identity cannot prove this behavior.
    user = User.objects.create_user("held-module-user")
    client.force_login(user)
    held = AppsModule.objects.create(
        module_name="owned-held-module", availability="coming_soon", visibility="public"
    )

    install = client.post("/apps/store/api/owned-held-module/install/")
    toggle = client.post("/apps/store/api/owned-held-module/toggle/")

    assert (
        (install.status_code, toggle.status_code),
        ModuleInstallation.objects.filter(user=user, module=held).exists(),
    ) == ((409, 409), False)


@pytest.mark.django_db
@requires_agents_django
def test_launcher_routes_builtin_agent_container_straight_to_the_app(
    client, monkeypatch
):
    # Arrange — the agent tile is a builtin foundation tile (leaf manifest
    # `builtin: true`): it links straight at /apps/agent-container/ for
    # its operators, with no store detour. Installing it explicitly still records
    # the row (the install endpoint is idempotent, not gated on builtin).
    monkeypatch.setenv(OPERATORS, "agents-launcher")
    user = User.objects.create_user("agents-launcher")
    client.force_login(user)
    ensure_builtin_modules()

    # Act
    before = next(
        t for t in client.get("/").context["tiles"] if t["name"] == "agent-container"
    )
    client.post("/apps/store/api/agent-container/install/")
    after = next(
        t for t in client.get("/").context["tiles"] if t["name"] == "agent-container"
    )

    # Assert — a builtin tile reads installed from the row itself, so it is
    # reachable (and already "installed") before any explicit install call.
    assert (before["is_installed"], before["launch_url"]) == (
        True,
        "/apps/agent-container/",
    )
    assert (after["is_installed"], after["launch_url"]) == (
        True,
        "/apps/agent-container/",
    )


OPERATORS = "SCITEX_AGENT_CONTAINER_LIFECYCLE_OPERATORS"


@pytest.fixture
def fleet(monkeypatch):
    """The fleet of two hosts behind the Agents app; nobody is listed as operator."""
    upstream = pytest.importorskip("scitex_agent_container._django.views")
    monkeypatch.setattr(upstream.RemoteFleet, "from_environment", lambda: _Fleet())
    monkeypatch.setenv(OPERATORS, "")
    monkeypatch.setenv("SCITEX_AGENT_CONTAINER_CROSSHOST_OPERATORS", "")
    return monkeypatch


@pytest.mark.django_db
@pytest.mark.parametrize("address", ["", "api/fleet", "launch/", "alice-local/"])
def test_a_user_who_is_no_listed_operator_sees_nothing(client, fleet, address):
    # Arrange
    client.force_login(User.objects.create_user("alice"))
    # Act
    response = client.get(f"/apps/agent-container/{address}")
    # Assert
    assert response.status_code == 403


@pytest.mark.django_db
def test_staff_who_are_not_listed_see_nothing(client, fleet):
    # Arrange
    force_login_with_mfa(
        client, User.objects.create_user("agents-staff", is_staff=True)
    )
    # Act
    response = client.get("/apps/agent-container/api/fleet")
    # Assert
    assert response.status_code == 403


@pytest.mark.django_db
def test_a_listed_operator_sees_the_agents_of_this_host_only(client, fleet):
    # Arrange
    fleet.setenv(OPERATORS, "alice")
    client.force_login(User.objects.create_user("alice"))
    # Act
    payload = client.get("/apps/agent-container/api/fleet").json()
    # Assert
    assert (payload["identity"], [row["name"] for row in payload["agents"]]) == (
        "alice",
        ["alice-local"],
    )


def test_agent_container_leaf_manifest_declares_the_foundation_tile():
    """The single Agent Container tile is leaf-declared (operator 2026-10-23).

    Hub reads the installed leaf manifest live (registry._resolve_leaf_manifest):
    slug "agent-container" tiles into foundation with the short label. This pins
    the hub side of that cross-repo contract; the leaf side is pinned by the
    leaf repo's own tests. Skipped where the leaf package is not installed.
    """
    leaf = pytest.importorskip(
        "scitex_agent_container._django",
        reason="scitex-agent-container is not installed",
    )

    # Arrange
    manifest_path = Path(leaf.__file__).resolve().parent / "manifest.json"
    # Act
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    # Assert
    assert manifest["slug"] == "agent-container"
    assert manifest["label"] == "Agent Container"
    assert manifest["group"] == "foundation"
