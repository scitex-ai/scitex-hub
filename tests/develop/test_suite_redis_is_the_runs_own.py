"""The suite never writes to a running Hub's Redis (tests/_test_redis.py)."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.conf import settings

from tests import _test_redis

ROOT = Path(__file__).resolve().parents[2]
MEMORY = {
    "CACHES": {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    "CHANNEL_LAYERS": {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}},
    "CELERY_BROKER_URL": "memory://",
}
REAL = {
    "CACHES": {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache"}},
    "CHANNEL_LAYERS": {"default": {"BACKEND": "channels_redis.core.RedisChannelLayer"}},
    "CELERY_BROKER_URL": "redis://redis:6379/1",
}


@pytest.fixture
def memory_mode():
    if os.environ.get(_test_redis.MODE_ENV, "memory") != "memory":
        pytest.skip("external mode: the workflow's service container is the server")


def test_this_run_reaches_no_server(memory_mode):
    # Arrange
    current = settings
    # Act
    found = _test_redis.servers_in(current)
    # Assert
    assert found == []


def test_memory_settings_are_accepted(memory_mode):
    # Arrange
    current = SimpleNamespace(**MEMORY)
    # Act
    refused = _test_redis.refuse_real_servers(current)
    # Assert
    assert refused is None


@pytest.mark.parametrize("name", sorted(REAL))
def test_settings_with_a_real_server_are_refused(memory_mode, name):
    # Arrange
    current = SimpleNamespace(**{**MEMORY, name: REAL[name]})
    # Act
    refusal = pytest.raises(_test_redis.RealServer, match=name)
    # Assert
    with refusal:
        _test_redis.refuse_real_servers(current)


def _address_after(mode):
    """The address left in a process that was started with a real one."""
    code = (
        "import os; from tests._test_redis import provide_test_redis as p; p(); "
        "print(os.environ['SCITEX_HUB_REDIS_URL'])"
    )
    env = {
        **os.environ,
        _test_redis.MODE_ENV: mode,
        "SCITEX_HUB_REDIS_URL": "redis://redis:6379/0",
    }
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True
    )
    return done.stdout.strip() or done.stderr


@pytest.mark.parametrize(
    "mode, address",
    [("memory", "redis://127.0.0.1:1/0"), ("external", "redis://redis:6379/0")],
)
def test_a_real_address_stays_only_when_named_on_purpose(mode, address):
    # Arrange
    chosen = mode
    # Act
    left = _address_after(chosen)
    # Assert
    assert left == address
