"""In-process execution routes are closed unless explicitly switched on.

* ``/platform/api/scitex/<module>/<function>/`` ran scitex functions inside
  the web process. It answers 404 to every caller by default -- session
  users and Bearer-JWT callers alike -- and even when switched on it runs
  only an explicit allowlist that can never include ``io``/``session``.
* ``/platform/api/jobs/<app>/submit/`` runs only jobs in a static registry;
  an unknown name is refused before any record is created.
* the legacy batch submit answers 410 by default and never reaches sbatch.

Real URLs, real middleware, real database.
"""

import json

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

pytestmark = [pytest.mark.security, pytest.mark.django_db]


@pytest.fixture
def member(db):
    return User.objects.create_user(username="member", password="pw-123456789")


def _bridge_url(module="io", function="load"):
    return reverse(
        "platform_api:scitex_call", kwargs={"module": module, "function": function}
    )


def _body(**kwargs):
    return json.dumps({"kwargs": kwargs})


# ------------------------------------------------------------------- bridge


def test_bridge_is_off_by_default():
    # Arrange
    from django.conf import settings as live

    # Act
    enabled = live.PLATFORM_SCITEX_BRIDGE_ENABLED
    # Assert
    assert enabled is False


def test_non_staff_session_user_gets_404_from_the_bridge(client, member):
    # Arrange
    client.force_login(member)
    # Act
    response = client.post(
        _bridge_url(), data=_body(path="/etc/hostname"), content_type="application/json"
    )
    # Assert
    assert response.status_code == 404


def test_bearer_jwt_caller_gets_404_from_the_bridge(client, member):
    # Arrange
    from rest_framework_simplejwt.tokens import RefreshToken

    token = str(RefreshToken.for_user(member).access_token)
    # Act
    response = client.post(
        _bridge_url(),
        data=_body(path="/etc/hostname"),
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
    )
    # Assert
    assert response.status_code == 404


def test_anonymous_caller_gets_404_from_the_bridge(client):
    # Arrange
    url = _bridge_url()
    # Act
    response = client.post(url, data=_body(), content_type="application/json")
    # Assert
    assert response.status_code == 404


@pytest.mark.parametrize(
    "module,function", [("io", "load"), ("io", "save"), ("session", "start")]
)
def test_switched_on_bridge_still_refuses_path_taking_modules(
    client, member, settings, module, function
):
    # Arrange
    settings.PLATFORM_SCITEX_BRIDGE_ENABLED = True
    client.force_login(member)
    # Act
    response = client.post(
        _bridge_url(module, function),
        data=_body(path="/etc/hostname"),
        content_type="application/json",
    )
    # Assert
    assert response.status_code == 403


@pytest.mark.parametrize("module", ["io", "session"])
def test_bridge_service_refuses_path_taking_modules(module):
    # Arrange
    from apps.infra.platform_app.services.scitex_bridge import bridge

    # Act
    call = lambda: bridge.ScitexBridge().call(module, "load", "/etc/hostname")  # noqa: E731
    # Assert
    with pytest.raises(bridge.ScitexBridgeError):
        call()


def test_bridge_allowlist_has_no_path_taking_module():
    # Arrange
    from apps.infra.platform_app.services.scitex_bridge import bridge

    # Act
    modules = {m for m, _ in bridge.ALLOWED_FUNCTIONS}
    # Assert
    assert modules.isdisjoint(bridge.DENIED_MODULES)


# ----------------------------------------------------------------- jobqueue


def test_jobqueue_view_refuses_an_unknown_job_name(client, member):
    # Arrange
    from apps.infra.platform_app.models import PlatformJob

    client.force_login(member)
    url = reverse("platform_api:job_submit", kwargs={"app": "infra.platform_app"})
    # Act
    response = client.post(
        url,
        data=json.dumps({"job_name": "anything"}),
        content_type="application/json",
    )
    # Assert
    assert (response.status_code, PlatformJob.objects.count()) == (404, 0)


def _submit_unknown(user):
    from apps.infra.platform_app.services.jobqueue.executor import (
        JobQueue,
        UnknownJob,
    )

    try:
        JobQueue().submit("stats", "not_registered", None, user)
    except UnknownJob:
        return "refused"
    return "accepted"


def test_jobqueue_service_refuses_an_unknown_job_name(member):
    # Arrange
    user = member
    # Act
    outcome = _submit_unknown(user)
    # Assert
    assert outcome == "refused"


def test_jobqueue_service_creates_no_record_for_an_unknown_job(member):
    # Arrange
    from apps.infra.platform_app.models import PlatformJob

    _submit_unknown(member)
    # Act
    count = PlatformJob.objects.count()
    # Assert
    assert count == 0


def test_worker_refuses_to_import_an_unregistered_job():
    # Arrange
    from apps.infra.platform_app.services.jobqueue.executor import (
        UnknownJob,
        _resolve_callable,
    )

    # Act
    call = lambda: _resolve_callable("legacy.notebook_app", "jobs.export_csv")  # noqa: E731
    # Assert
    with pytest.raises(UnknownJob):
        call()


# ------------------------------------------------------- legacy batch submit


def test_legacy_batch_submit_is_retired_by_default(client, member):
    # Arrange
    client.force_login(member)
    # Act
    response = client.post(
        reverse("console_app:api_submit_job"),
        data=json.dumps({"script_path": "/workspace/a.py"}),
        content_type="application/json",
    )
    # Assert
    assert (response.status_code, response.json()["operation"]) == (
        410,
        "compute.jobs.create",
    )
