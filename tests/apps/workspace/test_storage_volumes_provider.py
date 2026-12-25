"""The Storage leaf's volumes provider hands out only the requester's own dirs.

The provider lives at
``apps.workspace.apps_app.services.plugin_volumes.user_volumes`` — generic
hub infrastructure (user -> workspace mapping) consumed via
``SCITEX_STORAGE_VOLUMES_PROVIDER`` by any leaf that measures storage. It
names no plugin.

Real request objects, real users and real ComputeIdentity rows in the test
database. (This file used to define ``StorageVolumesProviderTests``, which
does not match ``python_classes = ["Test*"]``, so none of it ever ran.)
"""

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import RequestFactory

from apps.workspace.apps_app.services.plugin_volumes import user_volumes
from apps.workspace.console_app.models import ComputeIdentity


def _request(user, path="/apps/storage/"):
    request = RequestFactory().get(path)
    request.user = user
    return request


def _user(username):
    return get_user_model().objects.create_user(
        username=username, email=f"{username}@example.com", password="x-unused-x"
    )


def _volumes_by_key(user):
    return {volume["key"]: volume for volume in user_volumes(_request(user))}


@pytest.fixture
def cara_with_compute_identity(db):
    user = _user("vol_cara")
    ComputeIdentity.objects.create(
        user=user, username="cara-compute", uid=61001, gid=61001
    )
    return user


def test_anonymous_gets_no_volumes():
    # Arrange
    request = _request(AnonymousUser())
    # Act
    volumes = user_volumes(request)
    # Assert
    assert volumes == []


@pytest.mark.django_db
def test_without_a_compute_identity_only_the_workspace_volume_is_offered():
    # Arrange
    user = _user("vol_alice")
    # Act
    keys = list(_volumes_by_key(user))
    # Assert
    assert keys == ["workspace"]


@pytest.mark.django_db
def test_workspace_volume_is_the_users_own_data_root():
    # Arrange
    user = _user("vol_bob")
    # Act
    path = _volumes_by_key(user)["workspace"]["path"]
    # Assert
    assert path.endswith("/data/users/vol_bob")


def test_compute_identity_adds_the_compute_home_volume(cara_with_compute_identity):
    # Arrange
    user = cara_with_compute_identity
    # Act
    keys = set(_volumes_by_key(user))
    # Assert
    assert keys == {"workspace", "compute-home"}


def test_compute_home_is_the_identitys_own_home(cara_with_compute_identity):
    # Arrange
    user = cara_with_compute_identity
    # Act
    path = _volumes_by_key(user)["compute-home"]["path"]
    # Assert
    assert path.endswith("/scitex-u61001")
