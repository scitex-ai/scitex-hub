"""Link two accounts, list a user's linked accounts, and switch between them.

Every function takes the request so the audit row can record where the
attempt came from, and every refusal raises :class:`SwitchRefused` with a
message that is safe to show (it never says which credential was wrong).
"""

from __future__ import annotations

from django.contrib.auth import get_user_model, login, logout
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils.crypto import constant_time_compare
from django.utils.translation import gettext, gettext_lazy

from .models import AccountLink, AccountSwitchEvent
from .second_factor import second_factor_required, verify_second_factor

#: A person rarely holds more than a few accounts; a cap keeps the header
#: menu short and bounds what one compromised account can reach.
MAX_LINKS = 5

#: Wrong passwords / codes allowed per signed-in account before a cool-down.
MAX_FAILURES = 5
FAILURE_WINDOW_SECONDS = 15 * 60

#: The backend a switch signs in with (the password backend: every linked
#: account proved its password).
SWITCH_BACKEND = "django.contrib.auth.backends.ModelBackend"

BAD_CREDENTIALS = gettext_lazy("Those credentials did not match.")
TOO_MANY = gettext_lazy("Too many attempts. Try again in a few minutes.")
NOT_LINKED = gettext_lazy("That account is not linked to yours.")


class SwitchRefused(Exception):
    """A link or switch that must not happen; ``str()`` is safe to show."""


class NeedsReauthentication(SwitchRefused):
    """The target is a staff or superuser account: ask for its password."""

    def __init__(self, target):
        super().__init__(gettext("Enter this account's password to switch to it."))
        self.target = target


def is_privileged(user) -> bool:
    return bool(user.is_staff or user.is_superuser)


# ── audit ──────────────────────────────────────────────────────────────


def audit(request, action, actor, target=None, reason: str = "") -> None:
    from apps.client_ip import UNKNOWN_IP, get_client_ip

    ip = get_client_ip(request)
    AccountSwitchEvent.objects.create(
        actor=actor,
        target=target,
        actor_username=actor.get_username(),
        target_username=target.get_username() if target is not None else "",
        action=action,
        reason=reason[:100],
        ip_address=None if ip == UNKNOWN_IP else ip,
        user_agent=request.META.get("HTTP_USER_AGENT", "")[:500],
    )


# ── throttle ───────────────────────────────────────────────────────────


# Counted twice: per signed-in account (one session guessing many accounts)
# and per target username (many sessions guessing one account).


def _subjects(actor, target_name: str = "") -> list[str]:
    subjects = [f"actor:{actor.pk}"]
    if target_name:
        subjects.append(f"target:{target_name.strip().lstrip('@').lower()}")
    return [f"auth_app:account_switch:failures:{s}" for s in subjects]


def _check_throttle(actor, target_name: str = "") -> None:
    if any(
        (cache.get(key) or 0) >= MAX_FAILURES for key in _subjects(actor, target_name)
    ):
        raise SwitchRefused(TOO_MANY)


def _record_failure(actor, target_name: str = "") -> None:
    for key in _subjects(actor, target_name):
        if not cache.add(key, 1, FAILURE_WINDOW_SECONDS):
            try:
                cache.incr(key)
            except ValueError:
                cache.set(key, 1, FAILURE_WINDOW_SECONDS)


# ── credentials ────────────────────────────────────────────────────────


def proves_identity(user, password: str, code: str = "") -> bool:
    """Do ``password`` (and ``code`` when needed) sign in as ``user``?"""
    if user is None or not user.is_active or not password:
        return False
    if not user.check_password(password):
        return False
    if second_factor_required(user):
        return verify_second_factor(user, code)
    return True


def _find_user(username: str):
    User = get_user_model()
    username = (username or "").strip().lstrip("@")
    user = User.objects.filter(username=username).first()
    if user is None:
        # Same cost as a real check, so timing does not reveal who exists.
        User().set_password(username or "x")
    return user


# ── links ──────────────────────────────────────────────────────────────


def _pair(a, b):
    return (a, b) if a.pk < b.pk else (b, a)


def _link_is_current(link: AccountLink) -> bool:
    return constant_time_compare(
        link.low_auth_hash, link.low.get_session_auth_hash()
    ) and constant_time_compare(link.high_auth_hash, link.high.get_session_auth_hash())


def _links_of(user):
    return AccountLink.objects.filter(Q(low=user) | Q(high=user)).select_related(
        "low", "high"
    )


def linked_accounts(user) -> list:
    """The accounts ``user`` may switch to: current links to active accounts."""
    # Only a stored account can have links (request.user may be a token
    # identity, or a stand-in that is not a saved user row).
    if (
        not isinstance(user, get_user_model())
        or not user.is_authenticated
        or user.pk is None
    ):
        return []
    others = []
    for link in _links_of(user):
        other = link.high if link.low_id == user.pk else link.low
        if other.is_active and _link_is_current(link):
            others.append(other)
    return sorted(others, key=lambda u: u.get_username().lower())


def link_accounts(
    request,
    *,
    current_password: str,
    username: str,
    password: str,
    current_code: str = "",
    code: str = "",
):
    """Link ``request.user`` with the account named ``username``.

    Needs the CURRENT account's password too: links work both ways, so
    without it a stolen session could plant a way back into this account.
    """
    actor = request.user
    _check_throttle(actor, username)
    other = _find_user(username)
    proven = (
        other is not None
        and other.pk != actor.pk
        and proves_identity(actor, current_password, current_code)
        and proves_identity(other, password, code)
    )
    if not proven:
        _record_failure(actor, username)
        audit(
            request,
            AccountSwitchEvent.Action.REFUSED,
            actor,
            other,
            "link: bad credentials",
        )
        raise SwitchRefused(BAD_CREDENTIALS)
    if len(linked_accounts(actor)) >= MAX_LINKS:
        raise SwitchRefused(
            gettext("You can link at most %(max)s accounts.") % {"max": MAX_LINKS}
        )
    low, high = _pair(actor, other)
    with transaction.atomic():
        # A stale link for this pair (a password changed since) is replaced.
        AccountLink.objects.filter(low=low, high=high).delete()
        try:
            AccountLink.objects.create(
                low=low,
                high=high,
                low_auth_hash=low.get_session_auth_hash(),
                high_auth_hash=high.get_session_auth_hash(),
            )
        except IntegrityError as exc:  # a concurrent identical link
            raise SwitchRefused(gettext("Those accounts are already linked.")) from exc
    audit(request, AccountSwitchEvent.Action.LINK, actor, other)
    return other


def unlink_account(request, other_id) -> bool:
    """Remove the link between ``request.user`` and ``other_id``, if any."""
    actor = request.user
    other_pk = _as_int(other_id)
    if other_pk is None or other_pk == actor.pk:
        return False
    # Only a row that has the signed-in user on one side can ever match.
    low_pk, high_pk = sorted((actor.pk, other_pk))
    link = (
        AccountLink.objects.filter(low_id=low_pk, high_id=high_pk)
        .select_related("low", "high")
        .first()
    )
    if link is None:
        return False
    other = link.high if link.low_id == actor.pk else link.low
    link.delete()
    audit(request, AccountSwitchEvent.Action.UNLINK, actor, other)
    return True


def _as_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ── switch ─────────────────────────────────────────────────────────────


def switch_account(request, target_id, *, password: str = "", code: str = ""):
    """Sign this browser in as the linked account ``target_id``.

    The old session is flushed and a new one issued (new session key, new
    CSRF token), so nothing of the previous account's session carries over.
    """
    actor = request.user
    target = next(
        (u for u in linked_accounts(actor) if u.pk == _as_int(target_id)), None
    )
    if target is None:
        audit(
            request,
            AccountSwitchEvent.Action.REFUSED,
            actor,
            None,
            f"switch: not linked ({str(target_id)[:20]})",
        )
        raise SwitchRefused(NOT_LINKED)
    if is_privileged(target):
        if not password and not code:
            raise NeedsReauthentication(target)
        _check_throttle(actor, target.get_username())
        if not proves_identity(target, password, code):
            _record_failure(actor, target.get_username())
            audit(
                request,
                AccountSwitchEvent.Action.REFUSED,
                actor,
                target,
                "switch: privileged re-auth failed",
            )
            raise SwitchRefused(BAD_CREDENTIALS)

    browser_session = request.session.get_expire_at_browser_close()
    logout(request)
    login(request, target, backend=SWITCH_BACKEND)
    if browser_session:
        request.session.set_expiry(0)
    audit(request, AccountSwitchEvent.Action.SWITCH, actor, target)
    from apps.infra.auth_app.models import LoginHistory

    LoginHistory.log_login(target, request, method="other")
    return target
