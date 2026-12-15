#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: ./scripts/maintenance/umami_digest.py
"""Daily Umami digest: 5-8 lines of traffic metrics plus the biggest funnel drop.

Read-only. Every query runs with ``default_transaction_read_only=on`` and only
SELECTs from Umami's ``website_event`` and ``session`` tables. The output is plain
text on stdout (or JSON with ``--json``) so any notifier can deliver it; this script
never sends anything itself and is not scheduled here.

Connection (pick one):
  --docker-container NAME [--db-user USER]   psql inside the Postgres container
  --dsn 'host=... dbname=umami user=...'      psql over the network; the password
                                              comes from ~/.pgpass or PGPASSFILE,
                                              never from the command line

"Likely human" is a rough segment, not ground truth: visits from the excluded
countries, and visits that only fetched machine-oriented pages, are dropped.

Examples:
  umami_digest.py --docker-container scitex-hub-prod-postgres-1 --db-user umami_digest
  umami_digest.py --dsn 'host=127.0.0.1 port=5432 dbname=umami user=umami_digest' --days 7
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Sequence

DEFAULT_EXCLUDE_COUNTRIES = ("SG", "CN")
DEFAULT_MACHINE_PATHS = ("/docs/web-api/skill/",)
BASELINE_WINDOWS = 7


@dataclass(frozen=True)
class Stage:
    """One funnel step: a label and the event that marks it."""

    label: str
    kind: str  # "path" (url_path equals), "prefix" (url_path starts with) or "event" (event_name)
    values: tuple[str, ...]


DEFAULT_FUNNEL = (
    Stage("landing", "path", ("/", "/landing/")),
    Stage("signup page", "prefix", ("/auth/signup",)),
    Stage("sign_up", "event", ("sign_up",)),
    Stage("email_verified", "event", ("email_verified",)),
)

_UUID = re.compile(r"^[0-9a-fA-F-]{36}$")
_COUNTRY = re.compile(r"^[A-Z]{2}$")


def quote(value: str) -> str:
    """SQL string literal. Values come from CLI flags, never from page data."""
    if "\x00" in value:
        raise ValueError("NUL byte in SQL literal")
    return "'" + value.replace("'", "''") + "'"


def quote_list(values: Sequence[str]) -> str:
    return ", ".join(quote(v) for v in values) if values else "NULL"


def parse_stage(spec: str) -> Stage:
    """Parse ``label=kind:value[|value...]``, e.g. ``api key=event:api_key_create``."""
    label, sep, rest = spec.partition("=")
    kind, sep2, values = rest.partition(":")
    if not (sep and sep2 and label.strip() and values):
        raise argparse.ArgumentTypeError(
            f"bad stage {spec!r}; use label=kind:value[|value]"
        )
    if kind not in ("path", "prefix", "event"):
        raise argparse.ArgumentTypeError(
            f"bad stage kind {kind!r}; use path, prefix or event"
        )
    return Stage(label.strip(), kind, tuple(v for v in values.split("|") if v))


def _like_prefix(prefix: str) -> str:
    """LIKE pattern matching ``prefix`` literally, then anything (escape char ``\\``)."""
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%"


def stage_predicate(stage: Stage) -> str:
    if stage.kind == "path":
        return f"url_path in ({quote_list(stage.values)})"
    if stage.kind == "prefix":
        likes = [
            f"url_path like {quote(_like_prefix(v))} escape '\\'" for v in stage.values
        ]
        return "(" + " or ".join(likes) + ")"
    return f"event_name in ({quote_list(stage.values)})"


def build_sql(
    start_hours_ago: int,
    end_hours_ago: int,
    funnel: Sequence[Stage],
    exclude_countries: Sequence[str] = DEFAULT_EXCLUDE_COUNTRIES,
    machine_paths: Sequence[str] = DEFAULT_MACHINE_PATHS,
    website_id: str | None = None,
    top_n: int = 3,
) -> str:
    """One SELECT that returns the whole window's metrics as a JSON object."""
    for c in exclude_countries:
        if not _COUNTRY.match(c):
            raise ValueError(f"bad country code {c!r}")
    if website_id is not None and not _UUID.match(website_id):
        raise ValueError(f"bad website id {website_id!r}")
    site = f"and e.website_id = {quote(website_id)}::uuid" if website_id else ""
    flags = ",\n    ".join(
        f"bool_or({stage_predicate(s)}) as f{i}" for i, s in enumerate(funnel)
    )
    funnel_json = ", ".join(
        f"json_build_object('label', {quote(s.label)}, 'sessions', (select count(*) from fs where f{i}))"
        for i, s in enumerate(funnel)
    )
    return f"""
with ev as (
  select e.session_id, e.visit_id, e.created_at, e.url_path, e.event_type, e.event_name,
         e.referrer_domain, e.hostname, s.country, s.device
  from website_event e join session s on s.session_id = e.session_id
  where e.created_at >  now() - interval '{int(start_hours_ago)} hours'
    and e.created_at <= now() - interval '{int(end_hours_ago)} hours' {site}
),
pv as (select * from ev where event_type = 1),
visit as (
  select visit_id, max(session_id::text) as sid, count(*) as n,
         bool_and(url_path in ({quote_list(machine_paths)})) as machine_only,
         max(country) as c, max(device) as d
  from pv group by visit_id
),
hv as (select * from visit where not machine_only and coalesce(c, '') not in ({quote_list(exclude_countries)})),
hpv as (select pv.* from pv join hv using (visit_id)),
ordered as (
  select visit_id, url_path,
         row_number() over (partition by visit_id order by created_at) as rn,
         row_number() over (partition by visit_id order by created_at desc) as rd
  from hpv
),
hs as (select distinct sid from hv),
fs as (
  select session_id::text as sid,
    {flags}
  from ev where session_id::text in (select sid from hs) group by session_id
),
top_pages as (select url_path as k, count(distinct session_id) as v from hpv group by 1 order by 2 desc, 1 limit {int(top_n)}),
top_entry as (select url_path as k, count(*) as v from ordered where rn = 1 group by 1 order by 2 desc, 1 limit 1),
top_exit as (select url_path as k, count(*) as v from ordered where rd = 1 group by 1 order by 2 desc, 1 limit 1),
refs as (
  select referrer_domain as k, count(distinct visit_id) as v from hpv
  where coalesce(referrer_domain, '') <> '' and referrer_domain <> coalesce(hostname, '')
  group by 1 order by 2 desc, 1 limit {int(top_n)}
),
devices as (select coalesce(d, 'unknown') as k, count(distinct sid) as v from hv group by 1 order by 2 desc, 1)
select json_build_object(
  'visitors_all', (select count(distinct session_id) from ev),
  'visitors_human', (select count(*) from hs),
  'pageviews', (select count(*) from pv),
  'visits_human', (select count(*) from hv),
  'bounces_human', (select count(*) from hv where n = 1),
  'direct_visits_human', (select count(distinct visit_id) from hpv where coalesce(referrer_domain, '') = ''),
  'top_pages', coalesce((select json_agg(json_build_array(k, v)) from top_pages), '[]'),
  'top_entry', coalesce((select json_agg(json_build_array(k, v)) from top_entry), '[]'),
  'top_exit', coalesce((select json_agg(json_build_array(k, v)) from top_exit), '[]'),
  'referrers', coalesce((select json_agg(json_build_array(k, v)) from refs), '[]'),
  'devices', coalesce((select json_agg(json_build_array(k, v)) from devices), '[]'),
  'funnel', json_build_array({funnel_json})
);
"""


def run_psql(sql: str, args: argparse.Namespace) -> dict:
    env = dict(os.environ)
    env["PGOPTIONS"] = (
        env.get("PGOPTIONS", "") + " -c default_transaction_read_only=on"
    ).strip()
    psql = ["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1"]
    if args.docker_container:
        cmd = [
            "docker",
            "exec",
            "-i",
            "-e",
            f"PGOPTIONS={env['PGOPTIONS']}",
            args.docker_container,
            *psql,
            "-U",
            args.db_user,
            "-d",
            args.db_name,
        ]
    else:
        if re.search(r"password\s*=|:[^@/]*@", args.dsn):
            sys.exit("refusing a DSN with a password; use ~/.pgpass or PGPASSFILE")
        cmd = [*psql, "-d", args.dsn]
    out = subprocess.run(
        cmd, input=sql, capture_output=True, text=True, env=env, timeout=args.timeout
    )
    if out.returncode != 0:
        sys.exit(f"psql failed ({out.returncode}): {out.stderr.strip()[:500]}")
    return json.loads(out.stdout.strip().splitlines()[-1])


def biggest_drop(funnel: Sequence[dict]) -> dict | None:
    """The adjacent step pair with the lowest conversion (ties: most sessions lost)."""
    best = None
    for prev, cur in zip(funnel, funnel[1:]):
        if prev["sessions"] <= 0:
            continue
        rate = cur["sessions"] / prev["sessions"]
        lost = max(prev["sessions"] - cur["sessions"], 0)
        key = (rate, -lost)
        if best is None or key < best["_key"]:
            best = {
                "from": prev["label"],
                "to": cur["label"],
                "rate": rate,
                "lost": lost,
                "_key": key,
            }
    if best:
        best.pop("_key")
    return best


def _pairs(rows: Sequence[Sequence], sep: str = " · ") -> str:
    return sep.join(f"{k} {v}" for k, v in rows) if rows else "none"


def _pct(n: float, d: float) -> str:
    return f"{100.0 * n / d:.0f}%" if d else "n/a"


def format_digest(cur: dict, baseline: dict | None, label: str, hours: int) -> str:
    """5-8 lines of plain text. ``baseline`` holds the previous windows' totals."""
    trend = ""
    if baseline is not None:
        avg = baseline["visitors_human"] / BASELINE_WINDOWS
        change = (
            f"{100.0 * (cur['visitors_human'] - avg) / avg:+.0f}%" if avg else "n/a"
        )
        trend = f" (prev {BASELINE_WINDOWS}-window avg {avg:.0f}, {change})"
    funnel = cur["funnel"]
    drop = biggest_drop(funnel)
    entry = cur["top_entry"][0] if cur["top_entry"] else ["none", 0]
    exit_ = cur["top_exit"][0] if cur["top_exit"] else ["none", 0]
    lines = [
        f"Umami digest {label}, last {hours} h",
        f"Visitors: {cur['visitors_all']} all, {cur['visitors_human']} likely human{trend}; "
        f"pageviews {cur['pageviews']}; bounce {_pct(cur['bounces_human'], cur['visits_human'])} (human visits)",
        f"Top pages (human sessions): {_pairs(cur['top_pages'])}",
        f"Top entry -> exit: {entry[0]} {entry[1]} -> {exit_[0]} {exit_[1]}",
        f"Referrers: {_pairs(cur['referrers'])} (direct {cur['direct_visits_human']})",
        f"Devices (human): {_pairs(cur['devices'])}",
        "Funnel (human sessions): "
        + " -> ".join(f"{s['label']} {s['sessions']}" for s in funnel),
        (
            f"Biggest drop: {drop['from']} -> {drop['to']} "
            f"({100.0 * drop['rate']:.0f}% continue, {drop['lost']} lost)"
            if drop
            else "Biggest drop: n/a (no sessions at the first funnel step)"
        ),
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    conn = p.add_mutually_exclusive_group(required=True)
    conn.add_argument("--docker-container", help="Postgres container to psql into")
    conn.add_argument("--dsn", help="libpq connection string without a password")
    p.add_argument(
        "--db-user",
        default="umami_digest",
        help="role for --docker-container (default: umami_digest)",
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
    p.add_argument("--timeout", type=int, default=60)
    args = p.parse_args(argv)
    if args.days < 1:
        p.error("--days must be >= 1")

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
        print(
            json.dumps(
                {
                    "current": cur,
                    "baseline": baseline,
                    "biggest_drop": biggest_drop(cur["funnel"]),
                },
                indent=2,
            )
        )
    else:
        print(format_digest(cur, baseline, args.label, hours))
    return 0


if __name__ == "__main__":
    sys.exit(main())
