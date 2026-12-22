"""The chat that scitex-sdk ships is closed inside the Hub.

A packaged app may bring the SDK's own chat endpoint with it (figrecipe did).
It sends to ``SCITEX_APP_LLM_*`` directly, past the destination list, the
approvals and the turn records. The Hub's one way to a model is the assistant
pane, so the SDK's send functions refuse here, whoever mounts them.

``stream_chat(..., backend=...)`` with a backend of the Hub's own (the app
builder's, ``appmaker_agent``) is not affected.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

REFUSED = "This chat is closed. Use the AI pane of SciTeX Hub."


def _refuse(self, messages, **_options):
    logger.error("the SDK's own chat was called inside the Hub: refused")
    yield {"type": "error", "error": REFUSED}


def close_sdk_chat() -> None:
    """Close every backend the SDK chooses by itself; safe to call again."""
    from scitex_sdk.app._chat import _compatible

    _compatible._ConfiguredChatBackend.stream = _refuse
    try:
        # The package the SDK's chat came from, when it is still installed.
        from scitex_app._chat import _backends
    except ImportError:
        return
    for value in vars(_backends).values():
        if isinstance(value, type) and value.__module__ == _backends.__name__:
            if callable(getattr(value, "stream", None)):
                value.stream = _refuse


# EOF
