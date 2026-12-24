"""Where a number comes from: Clew's own answer, and nothing beside it.

``scitex_clew.origin`` takes a number as it is written and answers with every
registered claim that holds it, the file and place it was read from, the script,
the run, and what Clew's check says of it now. It registers and calculates
nothing (its check stores each claim's verdict). While the installed Clew does
not have the call yet, no number is known: this module never guesses one.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

#: The word of Clew's reports for a number that agrees with its source.
SUPPORTED, NOT_SUPPORTED = "supported", "not_supported"


def not_known() -> dict:
    return {"known": False, "matches": []}


def ask_clew(root, store, number: str) -> dict:
    """Clew's answer for *number* in the project at *root*."""
    import scitex_clew

    call = getattr(scitex_clew, "origin", None)
    if call is None or store is None:
        return not_known()
    try:
        with (
            scitex_clew.project_root(str(root)),
            scitex_clew.project_store(store.dsn, project_scope=store.project_scope),
        ):
            answer = call(number, project_root=str(root))
    except Exception:  # noqa: BLE001 - not known, and the log says why
        logger.exception("the origin of a number could not be read")
        return not_known()
    if not isinstance(answer, dict) or not answer.get("known"):
        return not_known()
    return answer


# EOF
