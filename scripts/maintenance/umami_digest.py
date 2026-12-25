#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: ./scripts/maintenance/umami_digest.py
"""Daily Umami digest: 8 lines of traffic metrics plus the biggest funnel drop.

Read-only. Every query runs with ``default_transaction_read_only=on`` and only
SELECTs from Umami's ``website_event`` and ``session`` tables. Output is aggregate
counts only (no session ids, IPs or user data): plain text on stdout, JSON with
``--json``, or a dated Markdown file with ``--out-dir``. This script never sends
anything itself.

Connection (pick one):
  --ssh-host HOST [--ssh-config FILE]        SQL on stdin to a forced-command SSH key
                                             on the database host (the scheduled
                                             route; see deployment/systemd/user/)
  --docker-container NAME [--db-user USER]   psql inside the Postgres container
  --dsn 'host=... dbname=umami user=...'      psql over the network; the password
                                              comes from ~/.pgpass or PGPASSFILE,
                                              never from the command line

"Likely human" is a rough segment, not ground truth: visits from the excluded
countries, and visits that only fetched machine-oriented pages, are dropped.

Examples:
  umami_digest.py --ssh-config ~/.config/umami-digest/ssh_config --ssh-host umami-digest \
      --out-dir ~/proj/scitex-hub/GITIGNORED/umami-digest
  umami_digest.py --docker-container scitex-hub-prod-postgres-1 --db-user umami_digest
  umami_digest.py --dsn 'host=127.0.0.1 port=5432 dbname=umami user=umami_digest' --days 7
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from typing import Sequence

from _umami_digest.funnel import (  # noqa: F401  (public API re-exported)
    BASELINE_WINDOWS,
    BRANCH_EVENTS,
    DEFAULT_EXCLUDE_COUNTRIES,
    DEFAULT_FUNNEL,
    DEFAULT_MACHINE_PATHS,
    FUNNEL_EVENTS,
    LEGACY_EVENT_ALIASES,
    MIN_DROP_SESSIONS,
    Stage,
    Step,
    as_step,
    biggest_drop,
    parse_stage,
    step_label,
)
from _umami_digest.report import format_digest  # noqa: F401
from _umami_digest.runner import (  # noqa: F401
    WAITING_FOR_ROLE,
    DigestError,
    failure_note,
    run_psql,
    write_report,
)
from _umami_digest.sql import (  # noqa: F401
    build_sql,
    quote,
    quote_list,
    stage_predicate,
)


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    conn = p.add_mutually_exclusive_group(required=True)
    conn.add_argument(
        "--ssh-host", help="host whose forced-command key runs the SQL read-only"
    )
    conn.add_argument("--docker-container", help="Postgres container to psql into")
    conn.add_argument("--dsn", help="libpq connection string without a password")
    p.add_argument(
        "--db-user",
        default="umami_digest",
        help="role for --docker-container (default: umami_digest)",
    )
    p.add_argument(
        "--ssh-config", help="ssh config file for --ssh-host (only that key is used)"
    )
    p.add_argument("--db-name", default="umami")
    p.add_argument(
        "--days", type=int, default=1, help="window length in days (default 1)"
    )
    p.add_argument("--website-id", help="limit to one Umami website (UUID)")
    p.add_argument(
        "--label", default="scitex.ai", help="site name shown in the first line"
    )
    p.add_argument(
        "--exclude-country",
        action="append",
        help="ISO code; repeatable (default: SG, CN)",
    )
    p.add_argument(
        "--machine-path",
        action="append",
        help="page that alone marks a non-human visit; repeatable",
    )
    p.add_argument(
        "--stage",
        action="append",
        type=parse_stage,
        help="funnel stage label=kind:value[|value]; repeatable, replaces the default",
    )
    p.add_argument(
        "--no-baseline",
        action="store_true",
        help="skip the previous-windows comparison",
    )
    p.add_argument(
        "--json", action="store_true", help="print metrics as JSON instead of text"
    )
    p.add_argument(
        "--out-dir",
        help="write <dir>/<YYYY-MM-DD>.md (local date); on error, a failure note there",
    )
    p.add_argument("--timeout", type=int, default=60)
    args = p.parse_args(argv)
    if args.days < 1:
        p.error("--days must be >= 1")
    if args.ssh_config and not args.ssh_host:
        p.error("--ssh-config needs --ssh-host")

    try:
        text = _digest(args)
    except DigestError as err:
        note = failure_note(err)
        print(note, file=sys.stderr)
        if args.out_dir:
            write_report(args.out_dir, f"NO DIGEST: {note}", dt.date.today())
        return 1
    if args.out_dir:
        print(write_report(args.out_dir, text, dt.date.today()))
    else:
        print(text)
    return 0


def _digest(args: argparse.Namespace) -> str:

    hours = 24 * args.days
    common = dict(
        funnel=args.stage or DEFAULT_FUNNEL,
        exclude_countries=tuple(args.exclude_country or DEFAULT_EXCLUDE_COUNTRIES),
        machine_paths=tuple(args.machine_path or DEFAULT_MACHINE_PATHS),
        website_id=args.website_id,
    )
    cur = run_psql(build_sql(hours, 0, **common), args)
    baseline = None
    if not args.no_baseline:
        baseline = run_psql(
            build_sql(hours * (BASELINE_WINDOWS + 1), hours, **common), args
        )
    if args.json:
        return json.dumps(
            {
                "current": cur,
                "baseline": baseline,
                "biggest_drop": biggest_drop(cur["funnel"]),
            },
            indent=2,
        )
    return format_digest(cur, baseline, args.label, hours)


if __name__ == "__main__":
    sys.exit(main())
