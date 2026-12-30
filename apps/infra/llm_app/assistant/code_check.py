"""Whether the check of the code the assistant writes works in this process.

The check is scitex-dev's linter with the rules of the installed packages.
When two of them declare the same rule, or one cannot be imported, the linter
loads no rule at all (``LinterPluginError``): the pane then refuses nothing,
or fails at the first tool that runs code. That was seen in an environment
with an old ``scitex`` beside a newer ``scitex-dev`` (2026-12-24), and nothing
had said so before a user asked for a figure.

So it is said when the Hub starts: in the log as an ERROR (which reaches the
error list of the staff), and by ``manage.py check`` (``llm_app.W003``).
"""

from __future__ import annotations

import logging

logger = logging.getLogger("scitex")


def problem(load=None) -> str:
    """Why the linter's rules do not load, naming the packages; ``""``: they do.

    ``load`` is scitex-dev's ``load_plugins``, which keeps what it loaded.
    """
    try:
        if load is None:
            from scitex_dev.linter._plugin_loader import load_plugins as load
        load()
    except Exception as exc:  # noqa: BLE001 - whatever it is, no code is checked
        return f"{type(exc).__name__}: {exc} (rules come from {_providers()})"
    return ""


def _providers() -> str:
    """The installed packages that bring rules, with their versions."""
    from importlib.metadata import entry_points

    points = entry_points(group="scitex_dev.linter.plugins")
    found = {f"{p.dist.name} {p.dist.version}" for p in points if p.dist is not None}
    return ", ".join(sorted(found)) or "no package"


def say_at_start(load=None) -> bool:
    """Log an ERROR when the check is off; whether it works."""
    why = problem(load)
    if why:
        logger.error(
            "The code the assistant writes is NOT checked in this process: %s", why
        )
    return not why


__all__ = ["problem", "say_at_start"]


# EOF
