#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: tests/apps/project_app/management/test_create_showcase_project.py
"""``manage.py create_showcase_project`` makes the paper that ``/demo/`` shows.

The real command, database and files (below a temporary data folder), and the
real pages. One assertion per test (STX-TQ007).
"""

import csv
import hashlib
import json

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import Client
from scipy import stats

from apps.infra.organizations_app.models import Organization
from apps.infra.project_app.management.commands.create_showcase_project import PAYLOAD
from apps.infra.project_app.models import Project

pytestmark = pytest.mark.django_db

NAMED = "scitex/example-paper"


@pytest.fixture
def users_root(tmp_path, settings):
    settings.USER_DATA_ROOT = tmp_path / "users"
    settings.SCITEX_HUB_SHOWCASE_PROJECT = NAMED
    settings.ALLOWED_HOSTS = ["testserver"]
    # /demo/ is rate limited; its counters live in the cache.
    cache.clear()
    return settings.USER_DATA_ROOT


def _snapshot(root):
    """Every file with its content and time, and the project's row."""
    files = {
        path.relative_to(root): (path.stat().st_mtime_ns, path.read_bytes())
        for path in root.rglob("*")
        if path.is_file()
    }
    return files, list(Project.objects.values())


def _claims():
    return json.loads((PAYLOAD / "claims.json").read_text())["claims"]


def _recorded_files():
    """``{path: hash}`` of every file the shipped Live Paper names."""
    report = json.loads((PAYLOAD / "evidence-report.json").read_text())
    recorded = {claim["source_file"]: claim["source_hash"] for claim in _claims()}
    for graph in report["graphs"].values():
        for node in graph["nodes"]:
            if "script" in node:
                recorded[node["script"]["file"]] = node["script"]["hash"]
            else:
                recorded[node["label"]] = node["hash"]
    return recorded


def test_the_command_makes_demo_show_the_paper(users_root):
    # Arrange
    call_command("create_showcase_project")
    # Act
    response = Client().get("/demo/")
    # Assert
    assert f"/apps/live-paper/?project={NAMED}" in response.content.decode()


def test_the_page_itself_says_that_the_data_are_made_up(users_root, compiled_catalogs):
    # Arrange: the paper says it in English; a Japanese visitor reads the page.
    call_command("create_showcase_project")
    client = Client()
    client.cookies["django_language"] = "ja"
    # Act
    body = client.get("/demo/").content.decode()
    # Assert
    assert "データは作りもので、何も測定していません" in body


def test_a_visitor_sees_the_figure(users_root):
    # Arrange
    call_command("create_showcase_project")
    # Act
    response = Client().get(f"/{NAMED}/blob/figz/sample_plot.png?mode=raw")
    # Assert
    assert response.status_code == 200


def test_the_paper_checks_its_sources_when_a_visitor_opens_it(users_root):
    # Arrange
    call_command("create_showcase_project")
    url = f"/apps/live-paper/api/live-status?level=2&project={NAMED}"
    # Act
    checked = Client().get(url).json()["claims"]
    # Assert
    assert [claim["status"] for claim in checked] == ["verified"] * len(_claims())


def test_the_paper_states_no_unregistered_number(users_root):
    # Arrange
    call_command("create_showcase_project")
    url = f"/apps/live-paper/api/claim-coverage?project={NAMED}"
    # Act
    scan = Client().get(url).json()
    # Assert
    assert (scan["state"], scan["findings"]) == ("complete", [])


def test_running_it_twice_changes_nothing(users_root):
    # Arrange
    call_command("create_showcase_project")
    before = _snapshot(users_root)
    # Act
    call_command("create_showcase_project")
    # Assert
    assert _snapshot(users_root) == before


def test_a_changed_file_is_put_back(users_root):
    # Arrange
    call_command("create_showcase_project")
    table = users_root / NAMED.replace("/", "/proj/") / "data/sample.csv"
    table.write_text("changed")
    # Act
    call_command("create_showcase_project")
    # Assert
    assert table.read_bytes() == (PAYLOAD / "data/sample.csv").read_bytes()


def test_nobody_can_sign_in_as_the_account(users_root):
    # Arrange
    call_command("create_showcase_project")
    # Act
    account = User.objects.get(username="scitex")
    # Assert
    assert (account.is_active, account.has_usable_password(), account.email) == (
        False,
        False,
        "",
    )


def test_a_persons_account_is_refused(users_root):
    # Arrange
    User.objects.create_user("scitex", password="A-person-1!")
    # Act
    command = "create_showcase_project"
    # Assert
    with pytest.raises(CommandError, match="a person's account"):
        call_command(command)


def test_an_organisation_of_that_name_keeps_its_own_account(users_root):
    # Arrange
    organization = Organization.objects.create(name="SciTeX", slug="scitex")
    # Act
    call_command("create_showcase_project")
    organization.refresh_from_db()
    # Assert
    assert organization.service_account.username == "scitex"


def test_no_name_in_the_setting_is_an_error(users_root, settings):
    # Arrange
    settings.SCITEX_HUB_SHOWCASE_PROJECT = ""
    # Act
    command = "create_showcase_project"
    # Assert
    with pytest.raises(CommandError, match="names no owner/slug"):
        call_command(command)


@pytest.mark.parametrize("path, recorded", sorted(_recorded_files().items()))
def test_every_recorded_file_ships_with_the_hash_it_had(path, recorded):
    # Arrange
    shipped = PAYLOAD / path
    # Act
    digest = hashlib.sha256(shipped.read_bytes()).hexdigest()
    # Assert
    assert digest == recorded


@pytest.mark.parametrize("claim", _claims(), ids=lambda claim: claim["claim_id"])
def test_a_visitor_can_open_the_source_file_of_every_claim(users_root, claim):
    # Arrange
    call_command("create_showcase_project")
    # Act
    response = Client().get(f"/{NAMED}/blob/{claim['source_file']}")
    # Assert
    assert response.status_code == 200


@pytest.mark.parametrize(
    "claim",
    [claim for claim in _claims() if claim["claim_type"] == "value"],
    ids=lambda claim: claim["claim_id"],
)
def test_every_number_stands_in_its_source_file(claim):
    # Arrange
    source = json.loads((PAYLOAD / claim["source_file"]).read_text())
    decimals = len(claim["claim_value"].partition(".")[2])
    # Act
    value = source[claim["source_keys"]["value"]["pointer"].strip("/")]
    # Assert: the text states it rounded to the decimals it prints.
    assert f"{value:.{decimals}f}" == claim["claim_value"]


def test_the_comparison_is_the_one_scipy_computes_from_the_table():
    # Arrange: a second way from the shipped table to the p-value.
    with (PAYLOAD / "data/seedlings.csv").open() as table:
        rows = list(csv.DictReader(table))
    groups = [
        [float(row["height_mm"]) for row in rows if row["lamp"] == lamp]
        for lamp in "BA"
    ]
    stated = json.loads((PAYLOAD / "results/seedling_comparison.json").read_text())
    # Act
    test = stats.ttest_ind(*groups, equal_var=False)
    # Assert
    assert (test.statistic, test.df, test.pvalue) == pytest.approx(
        (stated["t"], stated["df"], stated["p"])
    )


def test_the_report_says_that_the_interval_is_that_of_the_difference():
    """Up to scitex-stats 1.3.0 it stood after d, as if it were that of d."""
    # Arrange
    report = PAYLOAD / "results/seedling_test_report.json"
    # Act
    sentence = json.loads(report.read_text())["formatted"]
    # Assert
    assert "95% CI of the mean difference [1.10, 12.66]" in sentence


def test_the_p_value_leads_back_to_the_program_that_made_the_table():
    # Arrange
    report = json.loads((PAYLOAD / "evidence-report.json").read_text())
    claim = next(c for c in report["claims"] if c["claim_id"] == "seedling_p")
    # Act
    nodes = report["graphs"][claim["graph"]["ref"]]["nodes"]
    # Assert
    assert {node["script"]["file"] for node in nodes if "script" in node} == {
        "scripts/make_seedlings.py",
        "scripts/compare_seedlings.py",
    }


def test_the_paper_says_that_the_seedlings_are_made_up():
    # Arrange
    abstract = PAYLOAD / ".scitex/writer/01_manuscript/contents/abstract.tex"
    # Act
    text = abstract.read_text()
    # Assert
    assert "made-up heights of seedlings" in text


@pytest.mark.parametrize(
    "language, words",
    [
        ("en", "Each highlighted number in its paper was registered"),
        ("ja", "論文中で印の付いた数値はどれも主張として登録されていて"),
    ],
)
def test_the_page_claims_registration_only_for_the_highlighted_numbers(
    users_root, compiled_catalogs, language, words
):
    # Arrange: the "eight" pairs, for example, are a word and not registered.
    call_command("create_showcase_project")
    client = Client()
    client.cookies["django_language"] = language
    # Act
    body = client.get("/demo/").content.decode()
    # Assert
    assert words in body


@pytest.mark.parametrize("words", ["/home/", "Replace this", "Your Manuscript"])
def test_no_template_text_or_machine_path_ships(words):
    # Arrange
    texts = [path for path in PAYLOAD.rglob("*") if path.is_file()]
    # Act
    found = [path for path in texts if words.encode() in path.read_bytes()]
    # Assert
    assert found == []


if __name__ == "__main__":
    import os

    pytest.main([os.path.abspath(__file__)])

# EOF
