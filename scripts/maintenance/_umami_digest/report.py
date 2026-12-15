#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: ./scripts/maintenance/_umami_digest/report.py
"""The 8-line plain-text digest."""

from __future__ import annotations

from typing import Sequence

from .funnel import BASELINE_WINDOWS, biggest_drop


def _pairs(rows: Sequence[Sequence], sep: str = " · ") -> str:
    return sep.join(f"{k} {v}" for k, v in rows) if rows else "none"


def _pct(n: float, d: float) -> str:
    return f"{100.0 * n / d:.0f}%" if d else "n/a"


def _funnel_step_text(step: dict) -> str:
    parts = step.get("branches") or [step]
    return " / ".join(f"{b['label']} {b['sessions']}" for b in parts)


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
        "Funnel (human sessions): " + " -> ".join(_funnel_step_text(s) for s in funnel),
        (
            f"Biggest drop: {drop['from']} -> {drop['to']} "
            f"({100.0 * drop['rate']:.0f}% continue, {drop['lost']} lost)"
            if drop
            else "Biggest drop: n/a (no sessions at the first funnel step)"
        ),
    ]
    return "\n".join(lines)
