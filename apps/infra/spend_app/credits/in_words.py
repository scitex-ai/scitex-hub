"""The new sentences about money, in one place.

They wait for the operator's approval: they are shown only while
``settings.MONEY_TEXTS_V2_ENABLED`` is on. :func:`calls_use_credit` and
:func:`cap_comes_on_top` are ``""`` until then, and each page keeps the words it had.

They name no amount: the prices stand on the price list. The rule itself is
``services.api_admission``.
"""

from __future__ import annotations

from django.conf import settings
from django.utils.translation import gettext_lazy as _

CALLS_USE_CREDIT = _(
    "Calls are paid from your credit, the free credit of each month first. When it is "
    "used up, calls that calculate something stop (on a plan billed by use they go on "
    "up to your own spending limit); reading your projects and files still works."
)

#: What the spending cap is about; said where it is set.
CAP_COMES_ON_TOP = _(
    "The cap limits only what comes on top of your credit. While credit is left, "
    "everything runs, also with a cap of $0. Besides your plan and the credit you buy, "
    "you never pay more than this cap: work that has begun is finished, and what it "
    "costs beyond the cap is not charged."
)


#: What a key for an assistant leaves out (the key page). It takes the place of
#: "Nothing in your account."
ASSISTANT_KEY = _(
    "Reads everything you can see, and works in your projects: creates, changes and "
    "deletes projects and files, and registers results. It makes no PDFs, "
    "searches no web pages and changes nothing in your account. What it calculates or "
    "fetches uses your credit."
)


def approved() -> bool:
    return bool(getattr(settings, "MONEY_TEXTS_V2_ENABLED", False))


def calls_use_credit() -> str:
    """What a call costs, in the active language; "" while it is not approved."""
    return str(CALLS_USE_CREDIT) if approved() else ""


def cap_comes_on_top() -> str:
    """What the cap limits, in the active language; "" while it is not approved."""
    return str(CAP_COMES_ON_TOP) if approved() else ""


# EOF
