"""Store-bound MCP tools run against the CALLER'S project store (card
hub-mcp-claim-tools-project-store-20261204).

Real users and projects (Django test DB), real PostgreSQL stores (one schema
per tenant, plus a reachable ENVIRONMENT store), real scitex-writer and
scitex-clew calls behind real FastMCP tools mounted like the umbrella, and the
Hub middleware. No mocks.

* own project   -> the tools use that project's store;
* env store     -> reachable, and never written;
* foreign/missing project -> the same "Project not found." (no read, no write,
  no existence leak);
* no store      -> writer's no-store refusal / the same text for clew tools.
"""

from __future__ import annotations

import asyncio
import inspect
import os
import uuid
from urllib.parse import quote

import pytest
from django.contrib.auth.models import User
from django.test import override_settings
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError

from apps.infra.mcp_api.store_bound import (
    NO_STORE_MESSAGE,
    OUTSIDE_PROJECT_MESSAGE,
    PROJECT_NOT_FOUND_MESSAGE,
    PROJECT_REQUIRED_MESSAGE,
    caller_scope,
    install,
)
from apps.infra.project_app.models import Project

#: The middleware reads projects through sync_to_async, on another thread's
#: connection, which cannot see a test's uncommitted transaction. So the users
#: and projects are COMMITTED once per module (``world``), and removed after;
#: the tests themselves write only to the claim stores. (Per-test
#: ``transaction=True`` flushes every Hub table each time: ~90 s per test.)
pytestmark = pytest.mark.django_db

BASE_DSN = os.environ.get("SCITEX_STORE_DSN", "")


def _schema_dsn(schema: str) -> str:
    joiner = "&" if "?" in BASE_DSN else "?"
    return f"{BASE_DSN}{joiner}options={quote(f'-csearch_path={schema}', safe='')}"


@pytest.fixture(scope="module")
def schemas():
    """Throwaway schemas on the CI PostgreSQL; dropped after the module."""
    psycopg = pytest.importorskip("psycopg")
    if not BASE_DSN.startswith(("postgres://", "postgresql://")):
        pytest.skip("SCITEX_STORE_DSN must name a disposable PostgreSQL")
    created = []

    def make() -> str:
        schema = f"mcpstore_{uuid.uuid4().hex[:12]}"
        with psycopg.connect(BASE_DSN, autocommit=True) as conn:
            conn.execute(f'CREATE SCHEMA "{schema}"')
        created.append(schema)
        return _schema_dsn(schema)

    yield make
    with psycopg.connect(BASE_DSN, autocommit=True) as conn:
        for schema in created:
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')


def _mount(parent, child, name):
    keyword = (
        "namespace"
        if "namespace" in inspect.signature(parent.mount).parameters
        else "prefix"
    )
    parent.mount(child, **{keyword: name})


def _umbrella():
    parent = FastMCP("hub-umbrella")
    writer = FastMCP("writer")
    clew = FastMCP("clew")

    @writer.tool
    def writer_claim_add(project_dir: str, claim_id: str, value: float) -> dict:
        """Register a claim through scitex-writer."""
        from scitex_writer._mcp.handlers._claim import add_claim

        return add_claim(project_dir, claim_id, "value", {"value": value})

    @clew.tool
    def clew_list_claims() -> list:
        """List claim ids through scitex-clew."""
        import scitex_clew

        return sorted(c.claim_id for c in scitex_clew.list_claims(limit=1000))

    _mount(parent, writer, "writer")
    _mount(parent, clew, "clew")
    install(parent)
    return parent


def _call(user, project_ref, name, arguments):
    """(result data, refusal text) of one call made as ``user``."""

    async def go():
        async with Client(_umbrella()) as client:
            return await client.call_tool(name, arguments)

    try:
        with caller_scope(user, project_ref):
            return asyncio.run(go()).data, None
    except ToolError as exc:
        return None, str(exc)


def _ids_in(dsn: str, scope: str) -> list:
    import scitex_clew

    with scitex_clew.project_store(dsn, project_scope=scope):
        return sorted(c.claim_id for c in scitex_clew.list_claims(limit=1000))


@pytest.fixture(scope="module")
def world(tmp_path_factory, schemas, django_db_setup, django_db_blocker):
    tmp_path = tmp_path_factory.mktemp("mcp-project-store")
    with django_db_blocker.unblock():
        # bulk_create skips the account signals (repository host, unix user).
        a, b = User.objects.bulk_create(
            [
                User(username="mcp-a", is_active=True),
                User(username="mcp-b", is_active=True),
            ]
        )
        own, no_store, foreign = Project.objects.bulk_create(
            [
                Project(owner=a, name="Own", slug="own"),
                Project(owner=a, name="No store", slug="no-store"),
                Project(owner=b, name="Theirs", slug="theirs"),
            ]
        )
    users = {"a": a, "b": b}
    for project in (own, no_store, foreign):
        root = tmp_path / "data/users" / project.owner.username / "proj" / project.slug
        (root / "00_shared").mkdir(parents=True)
        (root / "01_manuscript/contents").mkdir(parents=True)
    stores = {"own": schemas(), "foreign": schemas(), "env": schemas()}
    tenants = {
        str(a.pk): {
            "tenant_id": str(uuid.uuid4()),
            "dsn": stores["own"],
            "projects": {str(own.pk): "scope-own"},
        },
        str(b.pk): {
            "tenant_id": str(uuid.uuid4()),
            "dsn": stores["foreign"],
            "projects": {str(foreign.pk): "scope-theirs"},
        },
    }
    saved = os.environ.get("SCITEX_STORE_DSN")
    os.environ["SCITEX_STORE_DSN"] = stores["env"]
    overrides = override_settings(
        BASE_DIR=tmp_path,
        SCITEX_STORE_TENANT_SECRETS=tenants,
        SCITEX_STORE_PROVISIONER_SECRET="",
    )
    overrides.enable()
    try:
        yield {"users": users, "stores": stores, "tmp": tmp_path}
    finally:
        overrides.disable()
        if saved is None:
            os.environ.pop("SCITEX_STORE_DSN", None)
        else:
            os.environ["SCITEX_STORE_DSN"] = saved
        with django_db_blocker.unblock():
            Project.objects.filter(pk__in=[own.pk, no_store.pk, foreign.pk]).delete()
            User.objects.filter(pk__in=[a.pk, b.pk]).delete()


def _add(world, project_ref, **extra):
    arguments = {"claim_id": "acc", "value": 0.91, **extra}
    return _call(world["users"]["a"], project_ref, "writer_writer_claim_add", arguments)


def test_own_project_writer_tool_writes_the_projects_store(world):
    # Arrange
    _add(world, "mcp-a/own")
    # Act
    ids = _ids_in(world["stores"]["own"], "scope-own")
    # Assert
    assert ids == ["acc"]


def test_own_project_clew_tool_reads_the_projects_store(world):
    # Arrange
    _add(world, "mcp-a/own")
    # Act
    data, _ = _call(world["users"]["a"], "mcp-a/own", "clew_clew_list_claims", {})
    # Assert
    assert data == ["acc"]


def test_env_store_is_reachable_but_never_written(world):
    # Arrange
    _add(world, "mcp-a/own")
    # Act
    ids = _ids_in(world["stores"]["env"], "scope-own")
    # Assert
    assert ids == []


def test_foreign_project_is_refused_as_not_found(world):
    # Arrange
    reference = "mcp-b/theirs"
    # Act
    _, refusal = _add(world, reference)
    # Assert
    assert refusal == PROJECT_NOT_FOUND_MESSAGE


def test_missing_project_gets_the_same_refusal(world):
    # Arrange
    reference = "mcp-b/does-not-exist"
    # Act
    _, refusal = _add(world, reference)
    # Assert
    assert refusal == PROJECT_NOT_FOUND_MESSAGE


def test_foreign_attempt_writes_nothing_to_their_store(world):
    # Arrange
    _add(world, "mcp-b/theirs")
    # Act
    ids = _ids_in(world["stores"]["foreign"], "scope-theirs")
    # Assert
    assert ids == []


def test_no_store_writer_tool_returns_writers_refusal(world):
    # Arrange
    reference = "mcp-a/no-store"
    # Act
    data, _ = _add(world, reference)
    # Assert
    assert "No claim store is configured for this project" in data["error"]


def test_no_store_clew_tool_is_refused_with_the_same_text(world):
    # Arrange
    expected = NO_STORE_MESSAGE.format(name="clew_clew_list_claims")
    # Act
    _, refusal = _call(
        world["users"]["a"], "mcp-a/no-store", "clew_clew_list_claims", {}
    )
    # Assert
    assert refusal == expected


def test_missing_project_header_is_refused_clearly(world):
    # Arrange
    expected = PROJECT_REQUIRED_MESSAGE.format(name="writer_writer_claim_add")
    # Act
    _, refusal = _add(world, None)
    # Assert
    assert refusal == expected


def test_path_outside_the_project_is_refused(world):
    # Arrange
    outside = str(world["tmp"] / "data/users/mcp-b/proj/theirs")
    # Act
    _, refusal = _add(world, "mcp-a/own", project_dir=outside)
    # Assert
    assert refusal == OUTSIDE_PROJECT_MESSAGE.format(argument="project_dir")
