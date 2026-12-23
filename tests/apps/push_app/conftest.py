"""A site with a key for push services, real servers, and devices."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
)
from django.core.cache import cache
from django.utils import translation

from apps.infra.push_app.models import PushSubscription
from apps.infra.push_app.services import keeper as keeper_service
from config.settings.settings_push import read_vapid_keys

from ._servers import Browser, Keeper, PushService


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def japanese():
    """The Japanese texts of this checkout, compiled as a deployment does."""
    script = ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    subprocess.run([sys.executable, str(script)], cwd=ROOT, check=True)
    translation.trans_real._translations.clear()
    yield
    translation.trans_real._translations.clear()


@pytest.fixture
def key_file(tmp_path):
    path = tmp_path / "vapid.pem"
    path.write_bytes(
        ec.generate_private_key(ec.SECP256R1()).private_bytes(
            Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
        )
    )
    return path


@pytest.fixture
def tasks_keep_the_connection():
    """Tasks run inside the test here and must not close its connection."""
    name = "CELERY_DB_CONN_MAX_AGE"
    before = os.environ.get(name)
    os.environ[name] = "3600"
    yield
    if before is None:
        del os.environ[name]
    else:
        os.environ[name] = before


@pytest.fixture
def push_site(settings, key_file, tasks_keep_the_connection):
    """This site has a key: notifications are on."""
    private, public = read_vapid_keys({"SCITEX_HUB_PUSH_VAPID_KEY_FILE": str(key_file)})
    settings.PUSH_VAPID_PRIVATE_KEY = private
    settings.PUSH_VAPID_PUBLIC_KEY = public
    settings.PUSH_VAPID_CONTACT = "mailto:hub@example.com"
    return settings


@pytest.fixture
def push_service(push_site):
    service = PushService()
    push_site.PUSH_SERVICE_HOSTS = [service.host]
    yield service
    service.close()


@pytest.fixture
def phone():
    return Browser()


@pytest.fixture
def person(db, django_user_model):
    return django_user_model.objects.create_user(username="push-person")


@pytest.fixture
def administrator(db, django_user_model):
    return django_user_model.objects.create_user(
        username="push-admin", is_staff=True, is_superuser=True
    )


@pytest.fixture
def add_device(push_service, phone):
    def add(user, path="/device", language="en"):
        return PushSubscription.objects.create(
            user=user,
            endpoint=f"{push_service.origin}{path}",
            language=language,
            **phone.keys,
        )

    return add


@pytest.fixture
def keeper(push_site):
    """A keeper that answers, asked by this site."""
    names = [keeper_service.LOCK, keeper_service.WAIT, keeper_service.FAILURES]
    cache.delete_many(names)
    served = Keeper()
    push_site.KEEPER_NOTIFY_ENABLED = True
    push_site.KEEPER_NOTIFY_RELAY = None
    push_site.SCITEX_SECURITY_KEEPER_REVIEW_RELAY = None
    push_site.SCITEX_SECURITY_KEEPER_REVIEW_SOCKET = served.path
    yield served
    served.close()
    cache.delete_many(names)
