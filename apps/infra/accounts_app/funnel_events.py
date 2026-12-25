#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""THE list of Umami funnel event names — one place, in funnel order.

Read by the hub (``umami_events.track`` refuses any other name), by the
template hook test (every ``data-funnel-event="..."`` must be a
:data:`CLIENT_EVENTS` name) and by the Umami digest
(``scripts/maintenance/umami_digest.py``), which reports the steps in the
order of :data:`FUNNEL_EVENTS`.

Where each event comes from:

==========================  ======  ===============================================
event                       side    fired when
==========================  ======  ===============================================
``signup_completed``        server  an account is created (e-mail form, Google /
                                    ORCID, guest upgrade); ``method`` says which
``email_verified``          server  the signup code is accepted (once per account)
``project_created``         server  a non-home project row is created;
                                    ``first_project`` is a boolean
``first_compile``           server  the user's FIRST successful manuscript compile
                                    (``kind`` = full / preview), never again
``live_paper_opened``       server  the Live Paper viewer page is served (200);
                                    ``signed_in`` is a boolean
``api_key_created``         server  an API key is minted; ``first_key`` boolean
``credit_purchase_started`` client  a click on any element carrying
                                    ``data-funnel-event="credit_purchase_started"``
``sign_up`` (legacy)        server  sent next to ``signup_completed`` so the series
                                    the dashboard already charts stays continuous
==========================  ======  ===============================================

PRIVACY: no event carries a username, e-mail, project name, id, key, IP or any
other identifier — only the coarse properties listed above.
"""

from __future__ import annotations

SIGNUP_COMPLETED = "signup_completed"
EMAIL_VERIFIED = "email_verified"
PROJECT_CREATED = "project_created"
FIRST_COMPILE = "first_compile"
LIVE_PAPER_OPENED = "live_paper_opened"
API_KEY_CREATED = "api_key_created"
CREDIT_PURCHASE_STARTED = "credit_purchase_started"

#: The name the old client-side tracker used for a completed signup form.
#: Still sent (server side now) so existing Umami charts keep their history.
LEGACY_SIGN_UP = "sign_up"

#: The funnel, in order. The digest reads this tuple.
FUNNEL_EVENTS: tuple[str, ...] = (
    SIGNUP_COMPLETED,
    EMAIL_VERIFIED,
    PROJECT_CREATED,
    FIRST_COMPILE,
    LIVE_PAPER_OPENED,
    API_KEY_CREATED,
    CREDIT_PURCHASE_STARTED,
)

LEGACY_EVENTS: tuple[str, ...] = (LEGACY_SIGN_UP,)

#: Fired by the browser (``static/shared/ts/utils/analytics.ts``, delegated
#: click listener on ``[data-funnel-event]``); everything else is server side.
CLIENT_EVENTS: frozenset[str] = frozenset({CREDIT_PURCHASE_STARTED})

SERVER_EVENTS: frozenset[str] = frozenset(
    set(FUNNEL_EVENTS) - CLIENT_EVENTS | set(LEGACY_EVENTS)
)

ALL_EVENTS: tuple[str, ...] = FUNNEL_EVENTS + LEGACY_EVENTS

__all__ = [
    "ALL_EVENTS",
    "API_KEY_CREATED",
    "CLIENT_EVENTS",
    "CREDIT_PURCHASE_STARTED",
    "EMAIL_VERIFIED",
    "FIRST_COMPILE",
    "FUNNEL_EVENTS",
    "LEGACY_EVENTS",
    "LEGACY_SIGN_UP",
    "LIVE_PAPER_OPENED",
    "PROJECT_CREATED",
    "SERVER_EVENTS",
    "SIGNUP_COMPLETED",
]

# EOF
