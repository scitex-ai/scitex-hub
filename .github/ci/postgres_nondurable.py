#!/usr/bin/env python3
# stx-allow-file: STX-S001  (reason: CI bootstrap that configures the job's database before any store or session can exist; it produces no data)
"""Make the job's throwaway PostgreSQL service non-durable, then prove it.

CI databases are created and dropped inside one job, so crash safety buys
nothing there, while every commit and checkpoint still waits on fsync to the
runner host's disk. Measured 2026-12-04 on an I/O-saturated runner host:
writes waited 660-880 ms and 26 postgres processes sat blocked on disk, so the
full suite ran into the 90-minute job limit and a service container died
mid-run (every database test then failed with "failed to resolve host").

GitHub service containers take no command line, so the server flags
(-c fsync=off ...) cannot be passed at start. All three settings are
reloadable (fsync and full_page_writes are sighup, synchronous_commit is
user), so ALTER SYSTEM plus pg_reload_conf() applies them to every session
opened afterwards: pytest-django's per-worker test databases included. The
service's data directory is also on tmpfs (see the workflows' service
`options`), so nothing is written to the host's disk at all.

Reads the same SCITEX_HUB_DB_*_DEV variables Django uses. Fails (exit 1) if
any setting does not read back "off": a durable database here is exactly the
slow configuration this exists to remove, so it must not pass silently.
"""

from __future__ import annotations

import os
import sys

import psycopg2

NON_DURABLE = ("fsync", "full_page_writes", "synchronous_commit")


def main() -> int:
    connection = psycopg2.connect(
        dbname=os.environ["SCITEX_HUB_DB_NAME_DEV"],
        user=os.environ["SCITEX_HUB_DB_USER_DEV"],
        password=os.environ["SCITEX_HUB_DB_PASSWORD_DEV"],
        host=os.environ["SCITEX_HUB_DB_HOST_DEV"],
        port=os.environ["SCITEX_HUB_DB_PORT_DEV"],
        connect_timeout=10,
    )
    connection.autocommit = True  # ALTER SYSTEM cannot run in a transaction
    with connection.cursor() as cursor:
        for setting in NON_DURABLE:
            cursor.execute(f"ALTER SYSTEM SET {setting} = off")
        cursor.execute("SELECT pg_reload_conf()")
    connection.close()

    # A NEW session, so the read-back reflects the reloaded server defaults.
    connection = psycopg2.connect(
        dbname=os.environ["SCITEX_HUB_DB_NAME_DEV"],
        user=os.environ["SCITEX_HUB_DB_USER_DEV"],
        password=os.environ["SCITEX_HUB_DB_PASSWORD_DEV"],
        host=os.environ["SCITEX_HUB_DB_HOST_DEV"],
        port=os.environ["SCITEX_HUB_DB_PORT_DEV"],
        connect_timeout=10,
    )
    observed = {}
    with connection.cursor() as cursor:
        for setting in (*NON_DURABLE, "data_directory"):
            cursor.execute(f"SHOW {setting}")
            observed[setting] = cursor.fetchone()[0]
    connection.close()

    for setting, value in observed.items():
        print(f"postgres SHOW {setting} = {value}")
    durable = [setting for setting in NON_DURABLE if observed[setting] != "off"]
    if durable:
        print(f"::error::CI postgres is still durable: {', '.join(durable)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
