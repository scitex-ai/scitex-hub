#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: ./scripts/maintenance/_umami_digest/funnel.py
"""Funnel steps, the hub's funnel events, and the biggest-drop rule."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from typing import Sequence, Union

DEFAULT_EXCLUDE_COUNTRIES = ("SG", "CN")
DEFAULT_MACHINE_PATHS = ("/docs/web-api/skill/",)
BASELINE_WINDOWS = 7
MIN_DROP_SESSIONS = 5  # smallest earlier step a "biggest drop" is judged on


@dataclass(frozen=True)
class Stage:
    """One funnel step: a label and the event that marks it."""

    label: str
    kind: str  # "path" (url_path equals), "prefix" (url_path starts with) or "event" (event_name)
    values: tuple[str, ...]


# The hub's funnel events, in funnel order. This is the one list the digest uses;
# the last two are alternatives after live_paper_opened (one funnel step).
FUNNEL_EVENTS = (
    "signup_completed",
    "email_verified",
    "project_created",
    "first_compile",
    "live_paper_opened",
    "api_key_created",
    "credit_purchase_started",
)
BRANCH_EVENTS = FUNNEL_EVENTS[-2:]
# Older event names still counted with their successor (same funnel step).
LEGACY_EVENT_ALIASES = {"signup_completed": ("sign_up",)}

# A funnel step is one Stage, or a tuple of Stages that are alternatives: the
# step counts sessions reaching any of them, and each is also reported.
Step = Union[Stage, "tuple[Stage, ...]"]


def _event_stage(name: str) -> Stage:
    return Stage(name, "event", (name, *LEGACY_EVENT_ALIASES.get(name, ())))


DEFAULT_FUNNEL: "tuple[tuple[Stage, ...], ...]" = (
    (Stage("landing", "path", ("/", "/landing/")),),
    (Stage("signup page", "prefix", ("/auth/signup",)),),
    *((_event_stage(e),) for e in FUNNEL_EVENTS if e not in BRANCH_EVENTS),
    tuple(_event_stage(e) for e in BRANCH_EVENTS),
)


def as_step(step: Step) -> "tuple[Stage, ...]":
    return step if isinstance(step, tuple) else (step,)


def step_label(step: Step) -> str:
    return " / ".join(s.label for s in as_step(step))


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


def biggest_drop(
    funnel: Sequence[dict], min_sessions: int = MIN_DROP_SESSIONS
) -> dict | None:
    """The adjacent step pair with the lowest conversion (ties: most sessions lost).

    Pairs whose earlier step has fewer than ``min_sessions`` sessions are too small
    to judge (1 -> 0 reads as "0%"), so they count only when no pair is large enough.
    """
    pairs = [
        (p, c) for p, c in zip(funnel, funnel[1:], strict=False) if p["sessions"] > 0
    ]
    large = [(p, c) for p, c in pairs if p["sessions"] >= min_sessions]
    best = None
    for prev, cur in large or pairs:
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
