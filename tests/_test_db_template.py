"""One migrated template database per run; each xdist worker clones it.

pytest-django gives every xdist worker its own test database and builds each
one by running every migration. The workers start together, so N workers ran
N full migrations at once against one server: about 140 s per worker on CI
(8 workers) and on an 80-core node, charged to whichever test first touched
the database -- which is why so many unrelated files looked ~150 s "slow" in
the JUnit durations.

Now the first worker to get here migrates ``<test db>_template`` once, under
a file lock, and every worker (that one included) takes its own database
with ``CREATE DATABASE ... TEMPLATE``, PostgreSQL's file-level copy. That is
how Django's own parallel runner builds its per-process databases
(``DatabaseCreation._clone_test_db``); only the coordination differs,
because xdist workers are independent processes rather than forks of one
runner. Each worker still owns and drops its database exactly as before; the
template is dropped by the xdist controller at the end of the session.
"""

from __future__ import annotations

import fcntl
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from tests._test_postgres import RUN_ID_ENV, run_database_name

#: CREATE DATABASE ... TEMPLATE refuses while any session is connected to the
#: template. The builder closes its connection before releasing the lock, but
#: PostgreSQL ends a backend asynchronously, so a clone may briefly see it.
_CLONE_ATTEMPTS = 50
_CLONE_RETRY_SECONDS = 0.2


def template_database_name() -> str:
    return f"{run_database_name()}_template"


@contextmanager
def _run_lock():
    path = Path(tempfile.gettempdir()) / (
        f"scitex-hub-test-template-{os.environ[RUN_ID_ENV]}.lock"
    )
    with open(path, "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _database_exists(connection, name: str) -> bool:
    with connection._nodb_cursor() as cursor:
        cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name])
        return cursor.fetchone() is not None


def _build_template(connection, setup_databases, verbosity: int) -> None:
    """Migrate the template database under its own name, then disconnect."""
    test_settings = connection.settings_dict["TEST"]
    worker_name = test_settings["NAME"]
    test_settings["NAME"] = template_database_name()
    try:
        old_config = setup_databases(
            verbosity=verbosity,
            interactive=False,
            aliases={connection.alias},
            serialized_aliases=set(),
        )
    finally:
        test_settings["NAME"] = worker_name
    # setup_databases pointed NAME at the template; give the worker's
    # connection back its original database (the server's, not a test one)
    # so nothing stays connected to the template.
    for alias_connection, old_name, _destroy in old_config:
        alias_connection.close()
        alias_connection.settings_dict["NAME"] = old_name


def _clone_template(connection, verbosity: int) -> str:
    """Create this worker's database from the template; return its name."""
    from django.db import DatabaseError

    target = connection.settings_dict["TEST"]["NAME"]
    template = template_database_name()
    if verbosity >= 1:
        print(f"Cloning test database {target!r} from {template!r}")
    with connection._nodb_cursor() as cursor:
        cursor.execute(f"DROP DATABASE IF EXISTS {_quote(target)}")
        for attempt in range(_CLONE_ATTEMPTS):
            try:
                cursor.execute(
                    f"CREATE DATABASE {_quote(target)} TEMPLATE {_quote(template)}"
                )
                break
            except DatabaseError as exc:
                if "being accessed by other users" not in str(exc):
                    raise
                if attempt == _CLONE_ATTEMPTS - 1:
                    raise
                time.sleep(_CLONE_RETRY_SECONDS)
    return target


def setup_worker_database(connection, serialize: bool, verbosity: int):
    """Give this xdist worker its database; return teardown_databases' config.

    The returned list has the shape ``django.test.utils.setup_databases``
    returns, so pytest-django's ``teardown_databases`` drops it unchanged.
    """
    from django.test.utils import setup_databases

    with _run_lock():
        if not _database_exists(connection, template_database_name()):
            _build_template(connection, setup_databases, verbosity)
        target = _clone_template(connection, verbosity)

    old_name = connection.settings_dict["NAME"]
    connection.close()
    connection.settings_dict["NAME"] = target
    # Mirror create_test_db's side effects for the worker's database.
    from django.conf import settings

    settings.DATABASES[connection.alias]["NAME"] = target
    if serialize:
        connection._test_serialized_contents = (
            connection.creation.serialize_db_to_string()
        )
    connection.ensure_connection()
    return [(connection, old_name, True)]


def drop_template() -> None:
    """Drop the run's template database (xdist controller, session end)."""
    if RUN_ID_ENV not in os.environ or "SCITEX_HUB_DB_HOST_DEV" not in os.environ:
        return
    import psycopg

    try:
        with psycopg.connect(
            host=os.environ["SCITEX_HUB_DB_HOST_DEV"],
            port=int(os.environ["SCITEX_HUB_DB_PORT_DEV"]),
            user=os.environ["SCITEX_HUB_DB_USER_DEV"],
            password=os.environ.get("SCITEX_HUB_DB_PASSWORD_DEV", ""),
            dbname="postgres",
            autocommit=True,
            connect_timeout=5,
        ) as conn:
            conn.execute(f"DROP DATABASE IF EXISTS {_quote(template_database_name())}")
    except psycopg.Error as exc:
        print(f"[tests] could not drop the template database: {exc}")
