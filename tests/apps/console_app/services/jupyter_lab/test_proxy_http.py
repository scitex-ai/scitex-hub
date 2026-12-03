"""The HTTP proxy at ``/<owner>/<slug>/jupyter/`` (real views, real loopback servers).

``upstream`` stands in for the project's JupyterLab; ``victim`` is another
service inside the configured port range that the hub must never reach on a
request's say-so (the old ``?port=`` SSRF, CodeQL #9385).
"""

from __future__ import annotations

import pytest
from django.test import Client

from .conftest import TOKEN, jupyter_settings, make_service

pytestmark = pytest.mark.django_db

URL = "/alice/eeg/jupyter/api/contents"
ORIGIN = "http://testserver"


@pytest.fixture
def proxy(settings, upstream, victim):
    jupyter_settings(settings, [upstream.port, victim.port])


@pytest.fixture
def running(proxy, project, upstream):
    return make_service(project, upstream.port)


@pytest.fixture
def other_running(proxy, other_project, victim):
    return make_service(other_project, victim.port)


def _client(user=None, **cookies):
    client = Client()
    if user is not None:
        client.force_login(user)
    for name, value in cookies.items():
        client.cookies[name] = value
    return client


# -- who may enter --------------------------------------------------------------


def test_anonymous_is_sent_to_login(running):
    # Arrange
    client = _client()
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 302


def test_anonymous_never_reaches_jupyter(running, upstream):
    # Arrange
    client = _client()
    # Act
    client.get(URL)
    # Assert
    assert upstream.requests == []


def test_anonymous_unsafe_method_is_forbidden(running):
    # Arrange
    client = _client()
    # Act
    response = client.post(
        URL, data="{}", content_type="application/json", HTTP_ORIGIN=ORIGIN
    )
    # Assert
    assert response.status_code == 403


def test_another_user_gets_404(running, stranger):
    # Arrange
    client = _client(stranger)
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 404


def test_another_user_never_reaches_jupyter(running, stranger, upstream):
    # Arrange
    client = _client(stranger)
    # Act
    client.get(URL)
    # Assert
    assert upstream.requests == []


def test_member_of_one_project_gets_404_on_another(running, other_running, member):
    # Arrange
    client = _client(member)
    # Act
    response = client.get("/mallory/other/jupyter/api/contents")
    # Assert
    assert response.status_code == 404


def test_member_of_one_project_never_reaches_the_other_projects_jupyter(
    running, other_running, member, victim
):
    # Arrange
    client = _client(member)
    # Act
    client.get("/mallory/other/jupyter/api/contents")
    # Assert
    assert victim.requests == []


def test_member_of_one_project_is_not_routed_to_their_own_jupyter(
    running, other_running, member, upstream
):
    # Arrange
    client = _client(member)
    # Act
    client.get("/mallory/other/jupyter/api/contents")
    # Assert
    assert upstream.requests == []


def test_owner_reaches_jupyter(running, owner):
    # Arrange
    client = _client(owner)
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 200


def test_owner_gets_jupyters_body(running, owner):
    # Arrange
    client = _client(owner)
    # Act
    response = client.get(URL)
    # Assert
    assert b"".join(response.streaming_content) == b'{"started": "now"}'


def test_member_gets_404_while_owner_only_is_on_by_default(running, member):
    # Arrange
    client = _client(member)
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 404


def test_member_never_reaches_jupyter_while_owner_only(running, member, upstream):
    # Arrange
    client = _client(member)
    # Act
    client.get(URL)
    # Assert
    assert upstream.requests == []


def test_member_reaches_jupyter_when_owner_only_is_off(settings, running, member):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_OWNER_ONLY = False
    client = _client(member)
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 200


# -- the target cannot be steered -----------------------------------------------


def test_port_parameter_does_not_reach_another_port(running, owner, victim):
    # Arrange
    client = _client(owner)
    # Act
    client.get(URL, {"port": victim.port})
    # Assert
    assert victim.requests == []


def test_host_parameter_does_not_reach_another_host(running, owner, victim):
    # Arrange
    client = _client(owner)
    # Act
    client.get(URL, {"host": "127.0.0.1", "port": victim.port})
    # Assert
    assert victim.requests == []


def test_port_parameter_is_still_served_by_the_projects_jupyter(
    running, owner, upstream, victim
):
    # Arrange
    client = _client(owner)
    # Act
    client.get(URL, {"port": victim.port})
    # Assert
    assert (
        upstream.requests[0]["path"]
        == f"/alice/eeg/jupyter/api/contents?port={victim.port}"
    )


def test_path_escaping_base_url_is_refused(running, owner, upstream):
    # Arrange
    client = _client(owner)
    # Act
    response = client.get("/alice/eeg/jupyter/api/../../../other/x")
    # Assert
    assert response.status_code == 400


# -- what reaches Jupyter -------------------------------------------------------


def test_jupyter_receives_the_service_token(running, owner, upstream):
    # Arrange
    client = _client(owner)
    # Act
    client.get(URL)
    # Assert
    assert upstream.requests[0]["headers"]["Authorization"] == f"token {TOKEN}"


def test_hub_authorization_header_never_reaches_jupyter(running, owner, upstream):
    # Arrange
    client = _client(owner)
    # Act
    client.get(URL, HTTP_AUTHORIZATION="Bearer hub-secret")
    # Assert
    assert "hub-secret" not in str(upstream.requests[0]["headers"])


def test_only_the_xsrf_cookie_reaches_jupyter(running, owner, upstream):
    # Arrange
    client = _client(owner, csrftoken="hubcsrf", _xsrf="2|x|y|1")
    # Act
    client.get(URL)
    # Assert
    assert upstream.requests[0]["headers"]["Cookie"] == "_xsrf=2|x|y|1"


def test_hub_session_cookie_never_reaches_jupyter(running, owner, upstream):
    # Arrange
    client = _client(owner)
    session = client.cookies["sessionid"].value
    # Act
    client.get(URL)
    # Assert
    assert session not in str(upstream.requests[0]["headers"])


def test_jupyters_other_cookies_never_come_back(running, owner):
    # Arrange: the fake Jupyter sets _xsrf AND username-jupyter (the hub's
    # own SessionMiddleware may re-issue sessionid; that is not Jupyter's).
    client = _client(owner)
    # Act
    response = client.get(URL)
    # Assert
    assert "username-jupyter" not in response.cookies


def test_returned_xsrf_cookie_is_scoped_to_base_url(running, owner):
    # Arrange
    client = _client(owner)
    # Act
    response = client.get(URL)
    # Assert
    assert response.cookies["_xsrf"]["path"] == "/alice/eeg/jupyter/"


# -- CSRF for unsafe methods ----------------------------------------------------


def test_unsafe_method_with_foreign_origin_is_forbidden(running, owner):
    # Arrange
    client = _client(owner)
    # Act
    response = client.post(
        URL,
        data="{}",
        content_type="application/json",
        HTTP_ORIGIN="https://evil.example",
    )
    # Assert
    assert response.status_code == 403


def test_unsafe_method_with_foreign_origin_never_reaches_jupyter(
    running, owner, upstream
):
    # Arrange
    client = _client(owner)
    # Act
    client.post(
        URL,
        data="{}",
        content_type="application/json",
        HTTP_ORIGIN="https://evil.example",
    )
    # Assert
    assert upstream.requests == []


def test_unsafe_method_without_origin_or_referer_is_forbidden(running, owner):
    # Arrange
    client = _client(owner)
    # Act
    response = client.post(URL, data="{}", content_type="application/json")
    # Assert
    assert response.status_code == 403


def test_unsafe_method_with_same_origin_is_forwarded(running, owner, upstream):
    # Arrange
    client = _client(owner)
    # Act
    client.post(
        URL,
        data='{"type": "notebook"}',
        content_type="application/json",
        HTTP_ORIGIN=ORIGIN,
        HTTP_X_XSRFTOKEN="2|x|y|1",
    )
    # Assert
    assert upstream.requests[0]["body"] == b'{"type": "notebook"}'


def test_unsafe_method_with_same_origin_referer_is_forwarded(running, owner, upstream):
    # Arrange
    client = _client(owner)
    # Act
    client.delete(URL, HTTP_REFERER=f"{ORIGIN}/alice/eeg/jupyter/lab")
    # Assert
    assert upstream.requests[0]["method"] == "DELETE"


# -- no running service ---------------------------------------------------------


def test_stopped_service_is_refused(proxy, project, owner, upstream):
    # Arrange
    make_service(project, upstream.port, status="stopped")
    client = _client(owner)
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 503


def test_stopped_service_never_reaches_jupyter(proxy, project, owner, upstream):
    # Arrange
    make_service(project, upstream.port, status="stopped")
    client = _client(owner)
    # Act
    client.get(URL)
    # Assert
    assert upstream.requests == []


def test_project_without_a_service_is_refused(proxy, project, owner):
    # Arrange
    client = _client(owner)
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 503


def test_starting_service_whose_job_is_pending_is_refused(
    proxy, project, owner, upstream, fake_slurm
):
    # Arrange
    fake_slurm.set(FAKE_SQUEUE_STATE="PENDING")
    make_service(project, upstream.port, status="starting", fresh=False)
    client = _client(owner)
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 503


def test_starting_service_that_becomes_healthy_is_served(
    proxy, project, owner, upstream, fake_slurm
):
    # Arrange
    make_service(project, upstream.port, status="starting", fresh=False)
    client = _client(owner)
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 200


def test_row_pointing_outside_the_port_range_is_refused(
    proxy, settings, project, owner, upstream
):
    # Arrange
    make_service(project, upstream.port)
    settings.SCITEX_HUB_JUPYTER_PORT_MIN = upstream.port + 1
    settings.SCITEX_HUB_JUPYTER_PORT_MAX = upstream.port + 1
    client = _client(owner)
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 503


def test_refusal_log_names_the_project_id_not_the_url_path(
    proxy, settings, project, owner, upstream, caplog
):
    # Arrange
    make_service(project, upstream.port)
    settings.SCITEX_HUB_JUPYTER_PORT_MIN = upstream.port + 1
    settings.SCITEX_HUB_JUPYTER_PORT_MAX = upstream.port + 1
    client = _client(owner)
    # Act
    with caplog.at_level("WARNING"):
        client.get(URL)
    # Assert
    assert [
        r.getMessage().split(":")[0]
        for r in caplog.records
        if "refused" in r.getMessage()
    ] == [f"JupyterLab proxy refused for project {project.pk}"]


def test_unconfigured_hub_is_refused(proxy, settings, running, owner):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_NODE = ""
    client = _client(owner)
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 503


def test_response_over_the_cap_fails_closed(proxy, settings, running, owner):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_MAX_BODY_BYTES = 4
    client = _client(owner)
    # Act
    response = client.get(URL)
    # Assert
    assert response.status_code == 502


def test_request_body_over_the_cap_is_refused(proxy, settings, running, owner):
    # Arrange
    settings.SCITEX_HUB_JUPYTER_MAX_BODY_BYTES = 4
    client = _client(owner)
    # Act
    response = client.put(
        URL, data="0123456789", content_type="text/plain", HTTP_ORIGIN=ORIGIN
    )
    # Assert
    assert response.status_code == 413
