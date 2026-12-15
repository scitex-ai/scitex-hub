"""A read-only API key cannot change data through a legacy DRF route.

``APIKeyAuthentication`` refuses unsafe methods for a key that holds no
write grant, even on a view that declares no scope of its own. The probe
view below declares nothing but ``IsAuthenticated``, as most legacy views
do; it runs through DRF's real authentication chain with real keys.
"""

import pytest
from django.contrib.auth.models import User
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from apps.infra.accounts_app.authentication import APIKeyAuthentication
from apps.infra.accounts_app.models import APIKey

pytestmark = [pytest.mark.security, pytest.mark.django_db]


class _Probe(APIView):
    authentication_classes = [APIKeyAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response({"ok": True})

    def post(self, request):
        return Response({"ok": True})


def _status(method, scopes):
    user = User.objects.create_user(username=f"probe-{method}", password=None)
    _key, raw = APIKey.create_key(user=user, name="probe", scopes=scopes)
    factory = APIRequestFactory()
    request = getattr(factory, method)("/probe/", HTTP_AUTHORIZATION=f"Bearer {raw}")
    return _Probe.as_view()(request).status_code


@pytest.mark.parametrize("scopes", [["*:read"], ["hub:projects:read"]])
def test_read_only_key_cannot_post(scopes):
    # Arrange
    method = "post"
    # Act
    status = _status(method, scopes)
    # Assert
    assert status == 403


@pytest.mark.parametrize("scopes", [["*:read"], ["hub:projects:read"]])
def test_read_only_key_can_still_read(scopes):
    # Arrange
    method = "get"
    # Act
    status = _status(method, scopes)
    # Assert
    assert status == 200


@pytest.mark.parametrize(
    "scopes", [["*"], ["hub:projects:write"], ["project:write"], ["*:write"]]
)
def test_key_with_a_write_grant_can_post(scopes):
    # Arrange
    method = "post"
    # Act
    status = _status(method, scopes)
    # Assert
    assert status == 200
