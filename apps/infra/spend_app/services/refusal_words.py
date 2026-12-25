"""Why an account waits, until when, and what to do: for a person and an AI alike."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext as _

from . import usage

if TYPE_CHECKING:
    from .gate import AccountStatus


def spend_settings_url() -> str:
    try:
        return reverse("spend_app:settings")
    except NoReverseMatch:  # pragma: no cover - urls not mounted
        return "/accounts/settings/spend/"


def billing_url() -> str:
    try:
        return reverse("accounts_app:billing")
    except NoReverseMatch:  # pragma: no cover
        return "/accounts/settings/billing/"


def starts_again() -> datetime:
    """When the month's limits begin anew: the first of next month, 00:00 UTC."""
    return usage.period_bounds()[2]


def message_for(code: str, status: AccountStatus | None = None) -> str:
    """Why, until when and what to do: for a person and for an AI alike."""
    if code in ("spend_cap_reached", "storage_read_only"):
        facts = {
            "on": f"{starts_again():%Y-%m-%d}",
            "url": spend_settings_url(),
            "cap": f"{status.cap_usd:.2f}" if status else "",
            "credit": f"{status.terms.included_compute_credit_usd:.2f}"
            if status
            else "",
            "gb": f"{status.terms.included_storage_gb:g}" if status else "",
        }
        paid = status is None or status.can_raise_cap
        if code == "storage_read_only":
            text = (
                _(
                    "Your files take more than the %(gb)s GB of your plan, and your "
                    "monthly spending cap of $%(cap)s is reached, so nothing can be "
                    "added now. You can read, download and delete files. Raise the cap "
                    "in Settings > Spend controls to add more: %(url)s"
                )
                if paid
                else _(
                    "Your files take more than the %(gb)s GB of the free plan, so "
                    "nothing can be added now. You can read, download and delete "
                    "files. Your usage is in Settings > Spend controls: %(url)s"
                )
            )
        else:
            text = (
                _(
                    "Your included credit is used up and your monthly spending cap of "
                    "$%(cap)s is reached, so new sessions and runs have to wait. They "
                    "start again on %(on)s (UTC), or at once when you raise the cap in "
                    "Settings > Spend controls: %(url)s. Your files stay, and you can "
                    "go on editing them."
                )
                if paid
                else _(
                    "The free computing time of this month ($%(credit)s) is used up, so "
                    "new sessions and runs have to wait. They start again on %(on)s "
                    "(UTC). Your files stay, and you can go on editing them. Your usage "
                    "is in Settings > Spend controls: %(url)s"
                )
            )
        return text % facts
    if code == "account_restricted":
        return _(
            "Your account is restricted because a payment did not go through. Your "
            "data is kept and readable; new compute and uploads resume once the "
            "payment is settled: %(url)s"
        ) % {"url": billing_url()}
    return _("This action is not available on your account right now.")


__all__ = ["billing_url", "message_for", "spend_settings_url", "starts_again"]
