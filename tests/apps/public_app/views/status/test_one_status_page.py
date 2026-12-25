"""Outsiders have one status page, and it is not on the server it reports on."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.urls import resolve

from apps.infra.public_app.views.status import health_checks, public_status
from tests.mfa_session import force_login_with_mfa

ELSEWHERE = "https://status.example.org/"
PAGES = ["/status/", "/server-status/"]
ROOT = Path(__file__).resolve().parents[5]


@pytest.fixture
def elsewhere(settings):
    settings.STATUS_PAGE_URL = ELSEWHERE


def _signed_in(client):
    user = get_user_model().objects.create_user(username="reader", password="x")
    client.force_login(user)
    return client


@pytest.mark.django_db
@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("query, language", [("", ""), ("?lang=ja", "?lang=ja")])
def test_an_outsider_is_led_to_the_status_page_in_his_language(
    client, elsewhere, page, query, language
):
    # Arrange
    address = page + query
    # Act
    response = client.get(address)
    # Assert
    assert (response.status_code, response["Location"]) == (302, ELSEWHERE + language)


@pytest.mark.django_db
@pytest.mark.parametrize("page", PAGES)
def test_a_person_with_an_account_is_led_there_too(client, elsewhere, page):
    # Arrange
    reader = _signed_in(client)
    # Act
    response = reader.get(page)
    # Assert
    assert response.get("Location") == ELSEWHERE


@pytest.mark.django_db
def test_an_administrator_keeps_the_page_of_the_host(client, elsewhere):
    # Arrange
    keeper = get_user_model().objects.create_user(
        username="keeper", password="x", is_staff=True
    )
    force_login_with_mfa(client, keeper)
    # Act
    response = client.get("/server-status/")
    # Assert
    assert response.status_code == 200


@pytest.mark.django_db
def test_no_cache_keeps_the_way_there(client, elsewhere):
    # Arrange
    address = "/server-status/"
    # Act
    kept = client.get(address)["Cache-Control"]
    # Assert
    assert "no-store" in kept


@pytest.mark.django_db
def test_a_hub_without_a_status_page_elsewhere_keeps_its_own(client, settings):
    # Arrange
    settings.STATUS_PAGE_URL = ""
    # Act
    response = client.get("/status/")
    # Assert
    assert response.status_code == 200


SECRET = "connection to server at 10.0.0.5, port 5432 failed for user scitex"
BROKEN = {
    "database": {"is_running": False, "error": SECRET},
    "redis": {"is_running": False, "error": SECRET},
    "ssh_services": [{"name": "Gateway", "is_running": False, "error": SECRET}],
    "api_services": [
        {"name": "Literature", "health_class": "warning", "details": SECRET},
        {"name": "Git", "health_class": "down", "error": SECRET},
    ],
}


@pytest.fixture
def rows(db):
    """The public rows; the record of the past is empty here."""
    return public_status._collect_services


def test_the_public_status_says_fixed_words_instead_of_an_error(rows):
    # Arrange
    readings = BROKEN
    # Act
    said = {row["name"]: row.get("detail", "") for row in rows(readings)[1:]}
    # Assert
    assert said == {
        "Database": "no answer",
        "Redis": "no answer",
        "Gateway": "no answer",
        "Literature": "slow or incomplete",
        "Git": "no answer",
    }


def test_the_full_error_is_in_our_own_log(rows, caplog):
    # Arrange
    caplog.set_level("WARNING", logger="scitex")
    # Act
    rows(BROKEN)
    # Assert
    assert sum(SECRET in record.getMessage() for record in caplog.records) == 5


def test_a_service_that_is_well_has_nothing_to_say(rows):
    # Arrange
    readings = {
        "api_services": [
            {"name": "Git", "health_class": "healthy", "details": "v1.22 at 10.0.0.5"}
        ]
    }
    # Act
    row = rows(readings)[-1]
    # Assert
    assert (row["status"], row["detail"]) == ("operational", "")


@pytest.fixture
def no_docker_host():
    before = os.environ.pop("DOCKER_HOST", None)
    yield
    if before is not None:
        os.environ["DOCKER_HOST"] = before


def test_docker_out_of_sight_is_not_down(tmp_path, no_docker_host):
    # Arrange: the web container gets no Docker socket on purpose.
    nowhere = str(tmp_path / "none")
    # Act
    said = health_checks.docker_out_of_reach("no socket", nowhere)
    # Assert
    assert (said["status"], said["health_class"]) == (
        "not visible from here",
        "unknown",
    )


def test_docker_that_should_answer_and_does_not_is_down(tmp_path, no_docker_host):
    # Arrange
    socket = tmp_path / "docker.sock"
    socket.touch()
    # Act
    said = health_checks.docker_out_of_reach("refused", str(socket))
    # Assert
    assert (said["status"], said["health_class"]) == ("unavailable", "down")


def _page_of_an_outage() -> str:
    return (ROOT / "deployment/docker/common/nginx/error-pages/502.html").read_text()


def test_the_page_of_an_outage_asks_an_address_that_exists():
    # Arrange: it reloads when this address answers; the old one never did.
    asked = re.search(r"x\.open\('GET','([^']+)'", _page_of_an_outage()).group(1)
    # Act
    name = resolve(asked).view_name
    # Assert
    assert name == "healthz"


def test_the_page_of_an_outage_links_no_status_page_of_the_server_that_is_down():
    # Arrange
    html = _page_of_an_outage()
    # Act
    dead = 'href="/server-status/"' in html
    # Assert
    assert (dead, 'href="https://status.scitex.ai/"' in html) == (False, True)


# EOF
