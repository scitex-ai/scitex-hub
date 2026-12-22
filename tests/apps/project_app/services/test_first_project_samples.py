#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A new "SciTeX Minimal" project carries the starter pipeline, with real lineage.

The starter (scitex-template) is seeded, then its script runs once bound to
the project's own Clew store. With a store, the abstract's sample claims are
supported by an evidence graph that reaches ``data/sample.csv``; without one
nothing runs and the plain-number abstract stays.

Real template clone, real subprocess run, real PostgreSQL store (a throwaway
schema in the test database); no mocks.
"""

import uuid
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from django.test import RequestFactory, override_settings
from scitex_sdk.host import StoreAccess

from apps.infra.project_app.services.first_project_samples import (
    SAMPLE_RELPATHS,
    first_project_run_step,
    record_first_project_run,
    seed_first_project_samples,
)
from apps.infra.project_app.services.writer_workspace_layout import (
    WRITER_WORKSPACE_RELPATH,
)

ABSTRACT = f"{WRITER_WORKSPACE_RELPATH}/01_manuscript/contents/abstract.tex"
OWNER, SLUG = "starter-owner", "first-project"


@pytest.fixture(name="minimal_project")
def _minimal_project(tmp_path):
    from scitex.template import clone_template

    project_path = tmp_path / SLUG
    clone_template(
        template_id="minimal", project_dir=str(project_path), git_strategy=None
    )
    (project_path / ".git").mkdir()  # the project root marker a Gitea clone has
    seed_first_project_samples(project_path)
    return project_path


def _request():
    request = RequestFactory().get("/new/")
    request.user = SimpleNamespace(username=OWNER, is_authenticated=True)
    return request


def _project():
    return SimpleNamespace(owner=SimpleNamespace(username=OWNER), slug=SLUG)


class SchemaStore:
    """The host store SPI: every project maps to one throwaway schema."""

    def __init__(self, dsn, scope):
        self.dsn, self.scope = dsn, scope

    def store_access(self, project_id, request):
        return StoreAccess(
            tenant_id=uuid.uuid4(),
            dsn=self.dsn,
            project_scope=self.scope,
            owner_role="scitex_cloud_owner",
        )


def _database_dsn():
    from django.db import connection

    settings = connection.settings_dict
    if "postgresql" not in settings["ENGINE"]:
        pytest.skip("the Clew store needs the PostgreSQL test database")
    user = quote(settings.get("USER") or "", safe="")
    password = quote(settings.get("PASSWORD") or "", safe="")
    auth = f"{user}:{password}@" if password else (f"{user}@" if user else "")
    host = settings.get("HOST") or "localhost"
    port = settings.get("PORT") or "5432"
    return f"postgresql://{auth}{host}:{port}/{settings['NAME']}"


@pytest.fixture(name="project_store")
def _project_store(transactional_db):
    import psycopg

    base = _database_dsn()
    schema = f"starter_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
    dsn = f"{base}?options={quote(f'-csearch_path={schema}', safe='')}"
    store = SchemaStore(dsn, f"hub-starter-{schema}")
    with override_settings(SCITEX_APP_MODE="hub", SCITEX_PROJECT_STORE=store):
        yield store
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')


@pytest.fixture(name="recorded_project")
def _recorded_project(minimal_project, project_store):
    recorded = record_first_project_run(_request(), _project(), minimal_project)
    # Every test below reads what the run wrote; when it did not finish (the
    # captured log names why, e.g. a timeout), say so here rather than as a
    # KeyError on a claim the run never registered.
    assert recorded is True, "the starter run did not finish; see the captured log"
    return minimal_project, project_store, recorded


def _evidence(project_path, store):
    import scitex_clew
    from scitex_clew._evidence_provider._report import build_evidence_report

    with scitex_clew.project_root(str(project_path)):
        with scitex_clew.project_store(store.dsn, project_scope=store.scope):
            report = build_evidence_report(Path(project_path), None, {})
    claims = {claim["claim_id"]: claim for claim in report["claims"]}
    # Evidence-report contract 1.5.0 (Clew 0.55.0) stores the shared part of
    # each graph once in report["graphs"]; a claim's graph is then a
    # {"ref": ...} delta. Resolve it with Clew's own reader rule; an older,
    # inline report needs nothing.
    shared = report.get("graphs") or {}
    for claim in claims.values():
        graph = claim.get("graph")
        if isinstance(graph, dict) and "ref" in graph:
            from scitex_clew._evidence_provider._shared import resolve_graph

            claim["graph"] = resolve_graph(graph, shared)
    return claims


def test_sample_files_exist_in_a_new_minimal_project(minimal_project):
    # Arrange
    expected = list(SAMPLE_RELPATHS)
    # Act
    missing = [
        relpath for relpath in expected if not (minimal_project / relpath).is_file()
    ]
    # Assert
    assert missing == []


def test_minimal_project_abstract_is_no_longer_the_placeholder(minimal_project):
    # Arrange
    abstract = minimal_project / ABSTRACT
    # Act
    text = abstract.read_text(encoding="utf-8")
    # Assert
    assert "data/sample.csv" in text


@override_settings(SCITEX_APP_MODE="hub", SCITEX_PROJECT_STORE=None)
def test_without_a_project_store_the_sample_figure_is_still_made(minimal_project):
    # Arrange
    record_first_project_run(_request(), _project(), minimal_project)
    # Act
    recipe = minimal_project / "figures" / "sample_plot.yaml"
    # Assert
    assert recipe.is_file()


@override_settings(SCITEX_APP_MODE="hub", SCITEX_PROJECT_STORE=None)
def test_without_a_project_store_the_starter_is_not_recorded(minimal_project):
    # Arrange
    request, project = _request(), _project()
    # Act
    recorded = record_first_project_run(request, project, minimal_project)
    # Assert
    assert recorded is False


@override_settings(SCITEX_APP_MODE="hub", SCITEX_PROJECT_STORE=None)
def test_without_a_project_store_the_abstract_keeps_plain_numbers(minimal_project):
    # Arrange
    record_first_project_run(_request(), _project(), minimal_project)
    # Act
    text = (minimal_project / ABSTRACT).read_text(encoding="utf-8")
    # Assert
    assert "\\vclaim" not in text


def test_with_the_project_store_the_starter_run_is_recorded(recorded_project):
    # Arrange
    _, _, recorded = recorded_project
    # Act
    outcome = recorded
    # Assert
    assert outcome is True


def test_recorded_abstract_cites_the_registered_claims(recorded_project):
    # Arrange
    project_path, _, _ = recorded_project
    # Act
    text = (project_path / ABSTRACT).read_text(encoding="utf-8")
    # Assert
    assert "\\vclaim{sample_response_max}" in text


def test_sample_claims_are_supported_by_evidence(recorded_project):
    # Arrange
    project_path, store, _ = recorded_project
    # Act
    states = {cid: c["state"] for cid, c in _evidence(project_path, store).items()}
    # Assert
    assert states == {
        "sample_response_min": "supported",
        "sample_response_max": "supported",
    }


def test_sample_claim_graph_reaches_the_sample_data(recorded_project):
    # Arrange
    project_path, store, _ = recorded_project
    # Act
    graph = _evidence(project_path, store)["sample_response_max"]["graph"]
    labels = {(node.get("kind"), node.get("label")) for node in graph["nodes"]}
    # Assert
    assert ("input", "data/sample.csv") in labels




class NotedStore:
    """A host store that has none for anybody, and notes who asked."""

    def __init__(self):
        self.asked = []

    def store_access(self, project_id, request):
        from scitex_sdk.host import CapabilityUnavailable

        self.asked.append((project_id, request.user.username))
        raise CapabilityUnavailable("no store")


@pytest.fixture(name="deferred_run")
def _deferred_run(db, django_user_model, tmp_path):
    """``(the store, the step)`` as the creation view gets them."""
    user = django_user_model.objects.create_user(OWNER)
    request = RequestFactory().get("/new/")
    request.user = user
    store = NotedStore()
    with override_settings(SCITEX_APP_MODE="hub", SCITEX_PROJECT_STORE=store):
        yield store, first_project_run_step(request, _project(), tmp_path / "gone")


def test_the_user_does_not_wait_for_the_project_store(deferred_run):
    # Arrange
    store, _step = deferred_run
    # Act
    asked = store.asked
    # Assert
    assert asked == []


def test_the_background_step_opens_the_store_as_the_user(deferred_run):
    # Arrange
    store, step = deferred_run
    # Act
    step()
    # Assert
    assert store.asked == [(f"{OWNER}/{SLUG}", OWNER)]
