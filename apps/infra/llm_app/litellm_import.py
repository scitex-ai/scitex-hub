"""Import LiteLLM so that a failed import cannot poison later ones.

``litellm/__init__`` imports ``litellm._logging`` early and only afterwards
defines module attributes that ``_logging``'s log filters read (for example
``request_correlation_in_logs``). If the first ``import litellm`` in a process
raises after that point, Python removes ``litellm`` from ``sys.modules`` but
keeps the submodules it already loaded. ``litellm._logging`` then still holds
the dead, half-built package, its handlers stay attached to the ``LiteLLM*``
loggers, and the next import reuses it: every later log record raises
``AttributeError: module 'litellm' has no attribute ...`` far from the real
cause, which was never reported.

``import_litellm()`` removes such leftovers before importing and again when the
import fails, so the original error is re-raised and every retry re-runs the
real import instead of finding a half-built package.
"""

from __future__ import annotations

import logging
import sys
from types import ModuleType

_PACKAGE = "litellm"


def _is_litellm_module_name(name: str) -> bool:
    return name == _PACKAGE or name.startswith(_PACKAGE + ".")


def _defined_by_litellm(obj: object) -> bool:
    return _is_litellm_module_name(getattr(type(obj), "__module__", "") or "")


def _detach_litellm_logging() -> None:
    """Remove handlers and filters that LiteLLM attached to stdlib loggers."""
    loggers: list[logging.Logger] = [logging.getLogger()]
    loggers += [
        lg
        for lg in list(logging.root.manager.loggerDict.values())
        if isinstance(lg, logging.Logger)
    ]
    for lg in loggers:
        for flt in [f for f in lg.filters if _defined_by_litellm(f)]:
            lg.removeFilter(flt)
        for handler in list(lg.handlers):
            if _defined_by_litellm(handler) or any(
                _defined_by_litellm(f) for f in handler.filters
            ):
                lg.removeHandler(handler)


def purge_partial_litellm() -> list[str]:
    """Drop the remains of a failed LiteLLM import; return the module names.

    Only acts when ``litellm`` itself is absent from ``sys.modules`` while some
    ``litellm.*`` submodule is present: that state only arises from an import
    that raised part-way. A complete (or in-progress) import keeps
    ``litellm`` in ``sys.modules`` and is left untouched.
    """
    if _PACKAGE in sys.modules:
        return []
    stale = [name for name in list(sys.modules) if _is_litellm_module_name(name)]
    if not stale:
        return []
    _detach_litellm_logging()
    for name in stale:
        sys.modules.pop(name, None)
    return stale


def import_litellm() -> ModuleType:
    """Return the ``litellm`` module, retrying cleanly after a failed import."""
    purge_partial_litellm()
    try:
        import litellm
    except BaseException:
        purge_partial_litellm()
        raise
    return litellm
