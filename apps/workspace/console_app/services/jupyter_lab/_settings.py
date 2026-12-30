"""Settings for project JupyterLab (``SCITEX_HUB_JUPYTER_*``).

Each value is read from Django settings first, then from the environment,
then from the default below. ``NODE`` and ``BIND_IP`` have NO default: a hub
that does not name them refuses to start a JupyterLab (fail closed) instead
of guessing a host.

``PYTHON`` belonged to the removed launcher, which ran JupyterLab from a host
venv as the hub's own uid. If it is still set (a stale ``.env``), loading the
settings is refused, so an old configuration fails visibly instead of being
silently ignored.

Every value is validated here, because several of them land in the address
the proxy connects to.
"""

from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ValidationError

PREFIX = "SCITEX_HUB_JUPYTER_"

#: A SLURM node or partition name: what lands in --nodelist/--partition.
_NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
#: A host name or IPv4 address the hub connects to.
_HOST_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9.-]{0,252}\Z")
#: Settings of the removed launcher; any non-empty value is refused.
LEGACY_NAMES = ("PYTHON",)

MIB = 1 << 20
GIB = 1 << 30
PORT_LOW = 1_024
PORT_HIGH = 65_535
WEEK_MINUTES = 7 * 24 * 60
HOUR_SECONDS = 60 * 60

DEFAULTS = {
    "GATEWAY_HOST": "host.docker.internal",
    "PORT_MIN": "18800",
    "PORT_MAX": "18899",
    # Conservative resource defaults; production sets its own (see the docs).
    "PARTITION": "",
    "TIME": "60",
    "CPUS": "1",
    "MEM_GB": "2",
    "MAX_PER_PROJECT": "1",
    "MAX_TOTAL": "2",
    # Proxy limits.
    "MAX_BODY_BYTES": str(64 * MIB),
    "WS_MAX_MESSAGE_BYTES": str(64 * MIB),
    "PROXY_TIMEOUT": "60",
    "PROBE_TIMEOUT": "2",
    "STATUS_TTL": "10",
}


class JupyterNotConfigured(ValidationError):
    """A required ``SCITEX_HUB_JUPYTER_*`` value is missing or invalid."""


@dataclass(frozen=True)
class JupyterSettings:
    node: str
    bind_ip: str
    gateway_host: str
    port_min: int
    port_max: int
    partition: str
    time_minutes: int
    cpus: int
    mem_gb: int
    max_per_project: int
    max_total: int
    max_body_bytes: int
    ws_max_message_bytes: int
    proxy_timeout: int
    probe_timeout: int
    status_ttl: int

    def port_allowed(self, port) -> bool:
        return (
            isinstance(port, int)
            and not isinstance(port, bool)
            and self.port_min <= port <= self.port_max
        )


def _raw(name: str) -> str:
    value = getattr(settings, PREFIX + name, None)
    if value is None:
        value = os.environ.get(PREFIX + name)
    if value is None:
        value = DEFAULTS.get(name, "")
    return str(value).strip()


def _int(name: str, low: int, high: int) -> int:
    raw = _raw(name)
    try:
        value = int(raw)
    except ValueError:
        raise JupyterNotConfigured(f"{PREFIX}{name} must be an integer, got {raw!r}")
    if not low <= value <= high:
        raise JupyterNotConfigured(f"{PREFIX}{name} must be in [{low}, {high}]")
    return value


def _match(name: str, pattern: re.Pattern, *, required: bool) -> str:
    value = _raw(name)
    if not value:
        if required:
            raise JupyterNotConfigured(
                f"JupyterLab is not available: {PREFIX}{name} is not set"
            )
        return ""
    if not pattern.match(value):
        raise JupyterNotConfigured(f"{PREFIX}{name} has an invalid value: {value!r}")
    return value


def _bind_ip() -> str:
    """The address JupyterLab listens on, on the node. Required, and never a
    wildcard: on a node with public interfaces ``0.0.0.0`` would put Jupyter
    on all of them behind nothing but its token."""
    raw = _raw("BIND_IP")
    if not raw:
        raise JupyterNotConfigured(
            f"JupyterLab is not available: {PREFIX}BIND_IP is not set"
        )
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        raise JupyterNotConfigured(f"{PREFIX}BIND_IP is not an IP address: {raw!r}")
    if addr.is_unspecified or addr.is_multicast or addr.is_reserved:
        raise JupyterNotConfigured(
            f"{PREFIX}BIND_IP must be a single unicast address, not {raw!r}"
        )
    return str(addr)


def _refuse_legacy() -> None:
    for name in LEGACY_NAMES:
        if _raw(name):
            raise JupyterNotConfigured(
                f"{PREFIX}{name} is set, but the launcher that used it was removed "
                "(it ran JupyterLab as the hub's own uid); unset it"
            )


def load_settings() -> JupyterSettings:
    """Return the validated settings, or raise :class:`JupyterNotConfigured`."""
    _refuse_legacy()
    port_min = _int("PORT_MIN", PORT_LOW, PORT_HIGH)
    port_max = _int("PORT_MAX", PORT_LOW, PORT_HIGH)
    if port_min > port_max:
        raise JupyterNotConfigured(f"{PREFIX}PORT_MIN is greater than PORT_MAX")
    return JupyterSettings(
        node=_match("NODE", _NAME_RE, required=True),
        bind_ip=_bind_ip(),
        gateway_host=_match("GATEWAY_HOST", _HOST_RE, required=True),
        port_min=port_min,
        port_max=port_max,
        partition=_match("PARTITION", _NAME_RE, required=False),
        time_minutes=_int("TIME", 1, WEEK_MINUTES),
        cpus=_int("CPUS", 1, 256),
        mem_gb=_int("MEM_GB", 1, 4_096),
        max_per_project=_int("MAX_PER_PROJECT", 0, 100),
        max_total=_int("MAX_TOTAL", 0, 10_000),
        max_body_bytes=_int("MAX_BODY_BYTES", 1, GIB),
        ws_max_message_bytes=_int("WS_MAX_MESSAGE_BYTES", 1, GIB),
        proxy_timeout=_int("PROXY_TIMEOUT", 1, HOUR_SECONDS),
        probe_timeout=_int("PROBE_TIMEOUT", 1, 30),
        status_ttl=_int("STATUS_TTL", 0, 300),
    )
