#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: src/scitex_hub/account/whoami.py
"""Python parity for ``scitex-hub account whoami``.

Same identity probe the CLI ``whoami`` verb uses — the v1 operation
``hub.users.get`` with ``user_id="me"`` (``GET /api/v1/hub/users/me``) — so an
agent-programmatic caller can confirm "is my key still valid?" without
shelling out.
"""

from __future__ import annotations


def whoami(*, server: str | None = None, call_fn=None) -> dict:
    """Return the account the configured key authenticates as.

    Args:
        server: Override server URL (default:
            :func:`scitex_hub._config._url.hub_url`).
        call_fn: Test seam, ``(operation_id, **params) -> dict``. Defaults to
            :func:`scitex_hub._v1.call_data`.

    Returns:
        The v1 ``me`` shape: ``id``, ``username``, ``full_name``, ``email``,
        ``plan``, ``is_staff``, ``created_at`` and ``credential``
        (``via``, ``scopes``, ``token_id``, ``expires_at``).

    Raises:
        scitex_hub._v1.HubApiError: no key or an invalid/expired one (401),
            or any other refusal — a ``RuntimeError`` with the server's
            problem detail.

    Example:
        >>> from scitex_hub.account.whoami import whoami
        >>> whoami()["username"]
        'ywatanabe'
    """
    if call_fn is None:
        from .._v1 import call_data as call_fn
    return dict(call_fn("hub.users.get", user_id="me", server=server))


# EOF
