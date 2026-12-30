#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Chat allowance: the browser-visible half of the daily free-message guarantee.

Card: hub-chat-free-daily-message-allowance-20260917 (operator 7971-7972).
SSOT: docs/product/PRIVATE_BETA_LOGIN_TO_WOW.md §6 — 10 SciTeX-funded messages
per day for every email-verified real user, with the selected model, the
remaining count and the reset time shown BEFORE sending.

Boundary: the accounting (atomic per-user quota, spend caps, kill switch,
idempotency) is backend and lives with the Hub service owner. This module only
normalises whatever that layer reports and decides which of three honestly
different states the surface is in. It never invents a number, because a
made-up "10 of 10 left" is worse than saying nothing: the user plans around it.

Consumed payload (from the backend, once it exists):

    {"state": "available", "model": "deepseek-chat", "remaining": 7,
     "total": 10, "reset_at": "2026-09-18T00:00:00Z",
     "reset_label": "2026-09-18 00:00 UTC"}
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

AVAILABLE = "available"
EXHAUSTED = "exhausted"
#: Signed in, but the email address is not proven yet: no allowance until it is.
UNVERIFIED = "unverified"
UNKNOWN = "unknown"

#: Where a user goes on after the free messages. No plan includes messages, so
#: none is offered here: who paid for one would have the same ten.
BYOK_URL = "/ai-setup/"


def _utc_label(reset_at: Optional[str]) -> str:
    """Turn an ISO reset timestamp into an explicit UTC label.

    The SSOT asks for an "explicit UTC reset time initially". A raw
    ``2026-09-18T00:00:00Z`` shown to a reader is technically the reset time and
    practically unreadable — and a timestamp with an offset (``+09:00``) read
    verbatim is actively misleading about WHEN. Both are normalised here, and
    anything unparseable yields no label rather than a raw string in the UI.
    """
    if not reset_at:
        return ""
    from datetime import datetime, timezone

    text = str(reset_at).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%-d %B %Y, %H:%M UTC")


def _hours_until(reset_at: str) -> int | None:
    """Whole hours until *reset_at*, at least 1: right in every time zone."""
    from datetime import datetime, timezone

    try:
        at = datetime.fromisoformat(str(reset_at).replace("Z", "+00:00"))
    except ValueError:
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    seconds = (at - datetime.now(timezone.utc)).total_seconds()
    return max(1, -(-int(seconds) // 3600))


def allowance_context(payload: Optional[Mapping[str, Any]]) -> dict:
    """Normalise a backend allowance payload into template context.

    ``None`` (no backend yet, request failed, not signed in) yields the explicit
    ``unknown`` state with no counts attached.
    """
    if not payload:
        return {"state": UNKNOWN, "model": "", "remaining": None,
                "total": None, "reset_at": "", "reset_label": "", "reset_hours": None}

    remaining = payload.get("remaining")
    state = payload.get("state")
    if state not in (AVAILABLE, EXHAUSTED, UNVERIFIED):
        # Derive it rather than trust a missing/odd state: a reported zero is
        # exhausted, anything else with a count is available, and no count is
        # unknown. This keeps the surface truthful even if the backend adds a
        # state name this client does not know yet.
        if remaining is None:
            state = UNKNOWN
        else:
            state = EXHAUSTED if int(remaining) <= 0 else AVAILABLE

    reset_at = payload.get("reset_at") or ""
    return {
        "state": state,
        "model": payload.get("model") or "",
        "remaining": None if remaining is None else int(remaining),
        "total": payload.get("total"),
        "reset_at": reset_at,
        # An explicit label wins; otherwise derive a readable UTC one, because the
        # partial must never print a raw timestamp at a reader.
        "reset_label": payload.get("reset_label") or _utc_label(reset_at),
        "reset_hours": _hours_until(reset_at),
    }


def allowance_for_request(request) -> dict:
    """The signed-in user's allowance on the chat page; ``unknown`` elsewhere.

    The chat pane is in the markup of every workspace page, hidden. Only the
    chat page itself (``/chat/``, which the dock panel embeds) shows a composer
    on arrival, so only there is the ledger read. A user with their own
    provider connection or a managed assistant does not use the allowance.
    """
    user = getattr(request, "user", None)
    if (
        user is None
        or not user.is_authenticated
        or getattr(request, "initial_pane", "") != "chat"
    ):
        return allowance_context(None)
    from apps.infra.llm_app.assistant.destinations import managed_for
    from apps.infra.llm_app.funded_chat.config import (
        FundedChatConfigurationError,
        load_funded_chat_config,
    )
    from apps.infra.llm_app.funded_chat.service import FundedChatService
    from apps.infra.llm_app.services.llm_service import UserLLMService

    if managed_for(user) or UserLLMService(user=user).connection:
        return allowance_context(None)
    try:
        config = load_funded_chat_config()
    except FundedChatConfigurationError:
        return allowance_context(None)
    snapshot = FundedChatService(config=config).snapshot(user)
    return allowance_context(snapshot.as_payload())


# EOF
