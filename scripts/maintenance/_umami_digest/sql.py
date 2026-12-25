#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: ./scripts/maintenance/_umami_digest/sql.py
"""SQL for one digest window: literal quoting and the single aggregate SELECT."""

from __future__ import annotations

import re
from typing import Sequence

from .funnel import (
    DEFAULT_EXCLUDE_COUNTRIES,
    DEFAULT_MACHINE_PATHS,
    Stage,
    Step,
    as_step,
    step_label,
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
    funnel: Sequence[Step],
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
    steps = [as_step(s) for s in funnel]
    flags = ",\n    ".join(
        f"bool_or({stage_predicate(st)}) as f{i}_{j}"
        for i, step in enumerate(steps)
        for j, st in enumerate(step)
    )

    def step_json(i: int, step: "tuple[Stage, ...]") -> str:
        any_flag = " or ".join(f"f{i}_{j}" for j in range(len(step)))
        obj = (
            f"'label', {quote(step_label(step))}, "
            f"'sessions', (select count(*) from fs where {any_flag})"
        )
        if len(step) > 1:
            branches = ", ".join(
                f"json_build_object('label', {quote(st.label)}, "
                f"'sessions', (select count(*) from fs where f{i}_{j}))"
                for j, st in enumerate(step)
            )
            obj += f", 'branches', json_build_array({branches})"
        return f"json_build_object({obj})"

    funnel_json = ", ".join(step_json(i, step) for i, step in enumerate(steps))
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
