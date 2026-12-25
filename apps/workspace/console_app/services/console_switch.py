"""Whether this server runs programs for people at all: the console's own switch.

Two questions, asked by the pages before they offer or request a start, and
again by whatever really starts a program (the terminal broker, a direct
terminal, the SSH gateway):

1. **Is the console switched on?** ``SCITEX_HUB_CONSOLE_ENABLED``, off unless a
   server's settings say otherwise. That an image, a scheduler or a broker is
   there says nothing: somebody has to decide it (:func:`require_console`).
2. **Whose account would the program have?** A person's own compute account, or
   the Hub's, which owns everybody's files. On a server that holds the folder of
   anybody else, a program under the Hub's account is not started
   (:func:`require_own_account`), whatever the switch says.

Both refusals are :class:`ConsoleOff`, a ``ContainerNotFoundError``: the known
state "this server offers no terminal", which every caller already shows to the
person and logs without raising an alarm.
"""

from __future__ import annotations

import logging

from django.conf import settings

logger = logging.getLogger(__name__)

#: What a visitor sees when this server offers no terminal. It names no host
#: path: the paths are operator detail and stay in the server log.
TERMINAL_UNAVAILABLE_MESSAGE = "Terminal is not available on this server yet."


class ContainerNotFoundError(Exception):
    """Raised when this server has no terminal image.

    This is a known deployment state (the server has no terminal image yet),
    not a fault: callers log it at WARNING and show ``user_message``. The
    exception text keeps the checked path for the operator log.
    """

    user_message = TERMINAL_UNAVAILABLE_MESSAGE


class ConsoleOff(ContainerNotFoundError):
    """No program is started on this server; ``user_message`` says so."""


def console_enabled() -> bool:
    """Only an explicit ``True`` in the settings counts."""
    return getattr(settings, "SCITEX_HUB_CONSOLE_ENABLED", False) is True


def require_console() -> None:
    if not console_enabled():
        raise ConsoleOff(
            "The console is switched off on this server (SCITEX_HUB_CONSOLE_ENABLED)."
        )


def require_remote_terminals() -> None:
    """Terminals on a person's own computer (projects with a remote connection)
    have a switch of their own, ``SCITEX_HUB_REMOTE_TERMINALS_ENABLED``: the
    person's programs run there, but ssh itself runs here."""
    if getattr(settings, "SCITEX_HUB_REMOTE_TERMINALS_ENABLED", False) is not True:
        raise ConsoleOff(
            "Remote terminals are switched off on this server "
            "(SCITEX_HUB_REMOTE_TERMINALS_ENABLED)."
        )


def _holds_others(username: str) -> bool:
    """Whether this server keeps a folder of anybody but *username*. A data
    folder that cannot be listed counts as somebody else's."""
    from config.data_roots import orgs_data_root, users_data_root

    for root, own in ((users_data_root(), username), (orgs_data_root(), None)):
        try:
            if any(e.name != own and e.is_dir() for e in root.iterdir()):
                return True
        except FileNotFoundError:
            continue
        except OSError as exc:
            logger.warning("Data folder %s cannot be listed: %s", root, exc)
            return True
    return False


def require_own_account(username: str, *, own: bool) -> None:
    """Refuse a program for *username* unless it runs under the person's *own*
    compute account, or nobody else's data is on this server."""
    if not own and _holds_others(username):
        raise ConsoleOff(
            f"A program for {username} would run under the Hub's own account on a "
            "server that holds other people's folders."
        )
