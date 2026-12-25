"""The test suite's PostgreSQL: a throwaway server, unique names per run.

Every pytest run gets a database nobody else can see, so parallel runs,
xdist workers and agents never meet, and no run can reach a shared,
development, production or fleet database.

Two modes, chosen by ``SCITEX_HUB_TEST_POSTGRES``:

``ephemeral`` (default; nothing to set up)
    The pytest process that loads tests/conftest.py first (the xdist
    controller, or the only process) starts a private PostgreSQL cluster:
    ``initdb`` + ``pg_ctl`` in a directory in memory (``/dev/shm``; on the
    disk only where that is too small), listening on a free loopback port
    with trust authentication, or a ``postgres:16`` container
    on a random loopback port when no PostgreSQL binaries are installed.
    xdist workers inherit its address through the environment. It is
    stopped and deleted when that process ends; a cluster left by a killed
    run is reaped by the next run on the same host.

``external`` (CI)
    Use the server the ``SCITEX_HUB_DB_*_DEV`` variables name. Only for a
    server that exists for this job alone (a workflow's service container).

In both modes the Django test database is ``test_scitex_hub_<run id>``,
plus pytest-django's ``_gw<N>`` suffix on xdist workers, and
``SCITEX_STORE_DSN`` (the store tests' schema root) points at the same
server. No credential is involved: the throwaway server trusts loopback, and
CI's service-container password exists only inside that job. A test that
ever needs a real external database must take its credential from the
keeper (scitex-security), never from code, config or logs.
"""

from __future__ import annotations

import atexit
import faulthandler
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
import uuid
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

from tests._test_redis import provide_test_redis

MODE_ENV = "SCITEX_HUB_TEST_POSTGRES"
RUN_ID_ENV = "SCITEX_HUB_TEST_RUN_ID"
#: Set by the process that started the server; inherited by xdist workers.
SERVER_ENV = "SCITEX_HUB_TEST_POSTGRES_SERVER"

USER = "scitex"
STORE_DB = "scitex_store_test"
IMAGE = "postgres:16"
#: A pytest process that has not started Django and its plugins by then hangs.
START_LIMIT_ENV = "SCITEX_HUB_TEST_START_LIMIT_SECONDS"
START_LIMIT_SECONDS = 600.0
LABEL = "scitex-hub-test-postgres"
# Durability is worthless for a database deleted at the end of the run.
SERVER_OPTIONS = (
    ("fsync", "off"),
    ("synchronous_commit", "off"),
    ("full_page_writes", "off"),
    ("max_connections", "300"),
    # The write-ahead log was five times the size of the data (2026-12-25).
    ("max_wal_size", "256MB"),
)
_NAME = "scitex-hub-test-postgres"
_DISK_DIR = Path(tempfile.gettempdir()) / _NAME
#: A file system in memory. Test runs, several at a time, kept the SSDs of the
#: shared machines busy with databases that nobody keeps (2026-12-25).
MEMORY = Path("/dev/shm")
#: Room a run may need there; one took 0.7 GB with four workers.
MEMORY_NEEDED_BYTES = 3 * 1024**3


@dataclass(frozen=True)
class Server:
    host: str
    port: int
    user: str
    password: str


def _pg_bindir() -> Path | None:
    """Directory holding initdb/pg_ctl, newest major version first."""
    found = shutil.which("initdb")
    if found:
        return Path(found).parent
    candidates = sorted(
        Path("/usr/lib/postgresql").glob("*/bin/initdb"),
        key=lambda p: (
            int(p.parent.parent.name) if p.parent.parent.name.isdigit() else 0
        ),
        reverse=True,
    )
    return candidates[0].parent if candidates else None


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_ready(server: Server, timeout: float = 60.0) -> None:
    import psycopg

    deadline = time.monotonic() + timeout
    while True:
        try:
            with psycopg.connect(
                host=server.host,
                port=server.port,
                user=server.user,
                password=server.password,
                dbname="postgres",
                connect_timeout=2,
            ):
                return
        except psycopg.OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)


# --------------------------------------------------------------------------
# Throwaway cluster: initdb + pg_ctl in a directory of its own
# --------------------------------------------------------------------------


def cluster_home(memory: Path = MEMORY, disk: Path = _DISK_DIR) -> Path:
    """Where a new cluster goes: in memory, or on the disk where that is too small.

    A container has 64 MB of ``/dev/shm`` unless it asks for more.
    """
    if os.access(memory, os.W_OK):
        if shutil.disk_usage(memory).free >= MEMORY_NEEDED_BYTES:
            return memory / _NAME
    print(
        f"[tests] the test database is on the disk ({disk}): {memory} has less than "
        f"{MEMORY_NEEDED_BYTES // 1024**3} GB free",
        file=sys.stderr,
    )
    return disk


def _reap_orphan_clusters(bindir: Path) -> None:
    """Stop and delete clusters whose owning pytest process is gone."""
    clusters = [*_DISK_DIR.glob("run-*"), *(MEMORY / _NAME).glob("run-*")]
    for cluster in clusters:
        owner = cluster / "owner.pid"
        try:
            pid = int(owner.read_text())
        except (OSError, ValueError):
            continue
        if _pid_alive(pid):
            continue
        subprocess.run(
            [
                str(bindir / "pg_ctl"),
                "stop",
                "-D",
                str(cluster / "data"),
                "-m",
                "immediate",
            ],
            capture_output=True,
            check=False,
        )
        shutil.rmtree(cluster, ignore_errors=True)


def _start_cluster(bindir: Path, run_id: str) -> Server:
    _reap_orphan_clusters(bindir)
    home = cluster_home()
    home.mkdir(parents=True, exist_ok=True)
    cluster = Path(tempfile.mkdtemp(prefix=f"run-{run_id}-", dir=home))
    (cluster / "owner.pid").write_text(str(os.getpid()))
    data = cluster / "data"
    subprocess.run(
        [
            str(bindir / "initdb"),
            "-D",
            str(data),
            "-U",
            USER,
            "--auth=trust",
            "-E",
            "UTF8",
            "--locale=C",
            "--no-sync",
        ],
        capture_output=True,
        check=True,
    )
    options = " ".join(f"-c {k}={v}" for k, v in SERVER_OPTIONS)
    for _attempt in range(5):
        port = _free_port()
        started = subprocess.run(
            [
                str(bindir / "pg_ctl"),
                "start",
                "-w",
                "-t",
                "60",
                "-D",
                str(data),
                "-l",
                str(cluster / "server.log"),
                "-o",
                f"-p {port} -c listen_addresses=127.0.0.1 "
                f"-c unix_socket_directories='' {options}",
            ],
            capture_output=True,
            check=False,
        )
        if started.returncode == 0:
            break
    else:
        raise RuntimeError(
            f"throwaway PostgreSQL did not start; see {cluster / 'server.log'}"
        )

    def stop() -> None:
        subprocess.run(
            [str(bindir / "pg_ctl"), "stop", "-D", str(data), "-m", "immediate"],
            capture_output=True,
            check=False,
        )
        shutil.rmtree(cluster, ignore_errors=True)

    atexit.register(stop)
    return Server("127.0.0.1", port, USER, "")


# --------------------------------------------------------------------------
# Fallback: a throwaway container
# --------------------------------------------------------------------------


def _reap_orphan_containers() -> None:
    listed = subprocess.run(
        [
            "docker",
            "ps",
            "-a",
            "--filter",
            f"label={LABEL}.host={socket.gethostname()}",
            "--format",
            f'{{{{.ID}}}} {{{{.Label "{LABEL}.pid"}}}}',
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    for line in listed.stdout.splitlines():
        cid, _, pid = line.partition(" ")
        if pid.isdigit() and not _pid_alive(int(pid)):
            subprocess.run(
                ["docker", "rm", "-f", cid], capture_output=True, check=False
            )


def _start_container(run_id: str) -> Server:
    _reap_orphan_containers()
    name = f"{LABEL}-{run_id}"
    command = [
        "docker",
        "run",
        "-d",
        "--rm",
        "--name",
        name,
        "--label",
        f"{LABEL}.host={socket.gethostname()}",
        "--label",
        f"{LABEL}.pid={os.getpid()}",
        "-e",
        f"POSTGRES_USER={USER}",
        "-e",
        "POSTGRES_HOST_AUTH_METHOD=trust",
        "--tmpfs",
        "/var/lib/postgresql/data",
        "-p",
        "127.0.0.1::5432",
        IMAGE,
    ]
    for key, value in SERVER_OPTIONS:
        command += ["-c", f"{key}={value}"]
    subprocess.run(command, capture_output=True, check=True)
    atexit.register(
        lambda: subprocess.run(
            ["docker", "rm", "-f", name], capture_output=True, check=False
        )
    )
    mapped = subprocess.run(
        ["docker", "port", name, "5432/tcp"], capture_output=True, text=True, check=True
    ).stdout.split()[0]
    return Server("127.0.0.1", int(mapped.rsplit(":", 1)[1]), USER, "")


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def _external_server() -> Server:
    return Server(
        os.environ["SCITEX_HUB_DB_HOST_DEV"],
        int(os.environ["SCITEX_HUB_DB_PORT_DEV"]),
        os.environ["SCITEX_HUB_DB_USER_DEV"],
        os.environ.get("SCITEX_HUB_DB_PASSWORD_DEV", ""),
    )


def _start_server(run_id: str) -> Server:
    bindir = _pg_bindir()
    if bindir is not None:
        server = _start_cluster(bindir, run_id)
    elif shutil.which("docker"):
        server = _start_container(run_id)
    else:
        raise RuntimeError(
            "no PostgreSQL for the test suite: install the PostgreSQL server "
            "binaries (initdb, pg_ctl) or Docker"
        )
    _wait_ready(server)
    import psycopg

    with psycopg.connect(
        host=server.host,
        port=server.port,
        user=server.user,
        dbname="postgres",
        autocommit=True,
    ) as conn:
        conn.execute(f'CREATE DATABASE "{STORE_DB}"')
    return server


def provide_test_postgres() -> None:
    """Point this process (and its children) at the run's own PostgreSQL.

    Sets the ``SCITEX_HUB_DB_*_DEV`` variables, ``SCITEX_STORE_DSN`` and the
    run id. Call before Django reads its settings; ``apply_to_django_settings``
    covers the case where pytest-django read them earlier.
    """
    os.environ.setdefault(RUN_ID_ENV, uuid.uuid4().hex[:10])
    run_id = os.environ[RUN_ID_ENV]
    mode = os.environ.get(MODE_ENV, "ephemeral")
    if mode == "external":
        server = _external_server()
        store_db = os.environ.get("SCITEX_HUB_DB_NAME_DEV", "postgres")
    elif mode == "ephemeral":
        inherited = os.environ.get(SERVER_ENV)
        if inherited:
            host, port = inherited.rsplit(":", 1)
            server = Server(host, int(port), USER, "")
        else:
            try:
                server = _start_server(run_id)
            except Exception as exc:  # noqa: BLE001 - reported, never silenced
                # Never fall back to whatever database the environment names:
                # that is how a test run reaches a shared one. Database tests
                # fail with "connection refused"; the rest still run.
                print(f"[tests] NO TEST DATABASE: {exc}", file=sys.stderr)
                server = Server("127.0.0.1", 1, USER, "")
            os.environ[SERVER_ENV] = f"{server.host}:{server.port}"
        store_db = STORE_DB
        os.environ["SCITEX_HUB_DB_NAME_DEV"] = STORE_DB
    else:
        raise RuntimeError(
            f"{MODE_ENV} must be 'ephemeral' or 'external', not {mode!r}"
        )

    os.environ["SCITEX_HUB_DB_HOST_DEV"] = server.host
    os.environ["SCITEX_HUB_DB_PORT_DEV"] = str(server.port)
    os.environ["SCITEX_HUB_DB_USER_DEV"] = server.user
    os.environ["SCITEX_HUB_DB_PASSWORD_DEV"] = server.password
    # A schema search_path only makes sense on the shared store server.
    os.environ.pop("SCITEX_HUB_DB_SCHEMA_DEV", None)
    if mode == "ephemeral" or not os.environ.get("SCITEX_STORE_DSN"):
        auth = f"{server.user}:{server.password}" if server.password else server.user
        os.environ["SCITEX_STORE_DSN"] = (
            f"postgresql://{auth}@{server.host}:{server.port}/{store_db}?connect_timeout=5"
        )


#: The rest of what settings_dev requires, as CI sets it, so ``pytest`` runs in
#: a fresh checkout with nothing exported. An explicit value always wins. The
#: secret key is random per run, so it is never a usable default.
def _settings_defaults() -> dict[str, str]:
    return {
        "SCITEX_HUB_DJANGO_SECRET_KEY": secrets.token_urlsafe(50),
        "SCITEX_HUB_GITEA_SSH_PORT_DEV": "2222",
        "SCITEX_HUB_GITEA_TOKEN_DEV": "",
        "SCITEX_HUB_TEST_MODE": "1",
    }


def provide_test_environment() -> None:
    """Everything the suite needs from the environment. Idempotent."""
    provide_test_postgres()
    provide_test_redis()
    for key, value in _settings_defaults().items():
        os.environ.setdefault(key, value)


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config, parser, args):
    """Run before pytest-django imports the Django settings.

    pytest-django reads the settings in this same hook, before any conftest
    is imported, and settings_dev resolves its database (and the store DSN)
    at import time. Loaded by ``-p tests._test_postgres`` in pyproject's
    addopts; tests/conftest.py calls ``provide_test_environment`` again for
    runs that clear addopts.

    A process that hangs while Django starts prints every thread's stack and
    exits: no test runs yet, so no test timeout applies, and an xdist run would
    wait for that worker for ever (2026-12-24, 90 minutes).
    """
    limit = float(os.environ.get(START_LIMIT_ENV) or START_LIMIT_SECONDS)
    faulthandler.dump_traceback_later(limit, exit=True, file=sys.__stderr__)
    provide_test_environment()


def pytest_sessionstart(session):
    """The process has started: hang_watchdog.py and test timeouts take over."""
    faulthandler.cancel_dump_traceback_later()


def run_database_name() -> str:
    """The run's Django test database; pytest-django adds ``_gw<N>`` per worker."""
    return f"test_scitex_hub_{os.environ[RUN_ID_ENV]}"


def apply_to_django_settings(settings) -> None:
    """Rewrite ``DATABASES['default']`` in place from the variables above.

    In place, because Django's connection handler shares these dicts; a
    reassignment would leave already-created connections on the old server.
    """
    db = settings.DATABASES["default"]
    db["NAME"] = os.environ["SCITEX_HUB_DB_NAME_DEV"]
    db["HOST"] = os.environ["SCITEX_HUB_DB_HOST_DEV"]
    db["PORT"] = os.environ["SCITEX_HUB_DB_PORT_DEV"]
    db["USER"] = os.environ["SCITEX_HUB_DB_USER_DEV"]
    db["PASSWORD"] = os.environ["SCITEX_HUB_DB_PASSWORD_DEV"]
    options = db.setdefault("OPTIONS", {})
    options.pop("options", None)  # the shared-store search_path
    db.setdefault("TEST", {})["NAME"] = run_database_name()
