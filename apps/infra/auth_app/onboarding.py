#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""THE onboarding authority — one typed answer to "what must this account do next?".

Card: hub-signup-email-stripe-funnel-20260917. PR #934 review, blockers 1, 2 and 7.

THE INTERFACE (kept deliberately tiny — the contract the auth and payment
surfaces share is written down in
``docs/product/ONBOARDING_AUTHORITY_INTERFACE.md``):

    begin_signup(user, email, source)       the email signup form made the account
    mark_verified(user, source)             the address is proven; signup is done
    begin_social_signup(user, provider)     a provider-verified social signup
    step_for(user) -> Step | None           authoritative, durable
    payment_required(user) -> bool          the PRODUCT GATE's single question
    mark_activated(user, pricing_id)        a PROVIDER confirmed the subscription
    next_url(user) -> str                   where to send the account now

WHY IT EXISTS. Before this module the funnel's state lived in two places that
never met: ``PendingSignup`` (deleted the instant the OTP was accepted) and the
presence of a ``PaymentMethod`` row. So a verified account that had never been
near a card was indistinguishable from a finished one, nothing enforced the
card requirement on any product route, and social signups never entered the
funnel at all — the review's blockers 1 and 7. The authority is the single
durable record every one of those paths now reads and writes.

WHAT IT DELIBERATELY IS NOT. Entitlement is not inferred from a saved card: a
``PaymentMethod`` may exist while the provider has never confirmed a
subscription, and that account is still at ``Step.PAYMENT``. Only
:func:`mark_activated`, driven by provider-confirmed webhook state, advances
the step.
"""

from __future__ import annotations

import logging
from typing import Optional

from django.db import transaction
from django.utils import timezone

from apps.infra.accounts_app import umami_events
from apps.infra.accounts_app.funnel_events import (
    EMAIL_VERIFIED,
    LEGACY_SIGN_UP,
    SIGNUP_COMPLETED,
)

from .models import OnboardingState, PendingSignup

logger = logging.getLogger(__name__)

__all__ = [
    "PAYMENT",
    "PRODUCT",
    "Step",
    "begin_signup",
    "begin_social_signup",
    "mark_verified",
    "mark_activated",
    "state_for",
    "step_for",
    "payment_required",
    "next_url",
]

#: The model's own choices, re-exported so callers can compare steps without
#: importing the model. ``PAYMENT``/``PRODUCT`` are the same strings, spelled
#: once, in the model.
Step = OnboardingState.Step
PAYMENT = OnboardingState.Step.PAYMENT
PRODUCT = OnboardingState.Step.PRODUCT


def state_for(user) -> Optional[OnboardingState]:
    """This account's authority row, or ``None`` when it is not in the funnel.

    ``None`` is a real answer, not a missing one: an account that never came
    through signup (an operator-created, migrated, or pre-funnel account) has no
    authority, is not on the payment path, and must never be gated.
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    return OnboardingState.objects.filter(user=user).first()


def step_for(user) -> Optional[str]:
    """The durable step, or ``None`` when the account is outside the funnel."""
    row = state_for(user)
    return row.step if row is not None else None


def _ensure(user, *, source: str) -> tuple[OnboardingState, bool]:
    """Create the authority for ``user`` at PAYMENT if it does not exist yet.

    Idempotent by construction (``get_or_create`` on a OneToOne), because both
    callers — the OTP verifier and the social adapter — can be reached twice for
    one account: a double-submitted verify, a replayed allauth callback. The
    second call must be a no-op, never a second row and never a reset of a row
    that has already reached PRODUCT.

    Returns ``(row, created)``: the funnel's analytics events fire only for the
    call that created the row, so a replay is never counted twice.
    """
    row, created = OnboardingState.objects.get_or_create(
        user=user,
        defaults={"step": PAYMENT, "source": source or ""},
    )
    if created:
        logger.info("Onboarding authority created for %s (source=%s)", user.pk, source)
    return row, created


def _track_signup(user, *, method: str) -> None:
    """Report a new account to the analytics funnel, from the server.

    ``sign_up`` is the name the old browser-side tracker used; it is sent next
    to ``signup_completed`` so the existing Umami series continues.
    """
    data = {"method": method}
    umami_events.track(SIGNUP_COMPLETED, data, user=user)
    umami_events.track(LEGACY_SIGN_UP, data, user=user)


def begin_signup(user, email: str = "", source: str = "email") -> None:
    """The account was just created by the email signup form.

    Reports the signup to analytics (the social path reports from
    :func:`begin_social_signup`). Nothing is written here, on purpose. The
    pre-verification half of the funnel stays in ``PendingSignup`` (its
    authority is about codes, not products), and creating the authority before
    the address is proven would make an unverified signup look verified to
    :func:`payment_required`.
    """
    _track_signup(user, method=source or "email")
    return None


def mark_verified(user, source: str = "email") -> OnboardingState:
    """The signup is COMPLETE: address proven, payment method still owed.

    One transaction, two effects, and both are load-bearing:

    * the ``PendingSignup`` marker is DELETED — it must not outlive the signup,
      or a later administrator deactivation of this account would find signup
      evidence where there is none (the PR #775 bypass);
    * the authority row is CREATED at PAYMENT — the fact that survives.

    Doing only the first is exactly the defect this fixes: verification left
    nothing behind, so "has this account finished signing up?" had no answer.
    """
    with transaction.atomic():
        # The funnel OWNS the plan choice from signup: it was recorded on the
        # marker (allowlisted ?plan=, else the newcomer default), so carrying
        # it onto the authority is not guessing — DELETING it (the old code)
        # is what produced the "will not guess" dead-end for every newcomer.
        marker = PendingSignup.objects.filter(user=user).first()
        signup_plan = (marker.plan if marker is not None else "") or ""
        PendingSignup.objects.filter(user=user).delete()
        row, created = _ensure(user, source=source)
        if created:
            umami_events.track(EMAIL_VERIFIED, {"method": source or "email"}, user=user)
        if signup_plan and not row.pricing_id:
            row.pricing_id = signup_plan
            row.save(update_fields=["pricing_id", "updated_at"])
        return row


def begin_social_signup(user, provider: str) -> OnboardingState:
    """A provider-verified social signup: same funnel, same authority.

    Blocker 7 was that Google/ORCID auto-signup redirected to ``/`` and never
    consulted the funnel's redirect policy at all, so a social account sailed
    past the payment step. Social signups do not go through OTP (the provider
    already proved the address), so this is the equivalent of
    :func:`mark_verified`, not of :func:`begin_signup`.

    A social signup names no plan, so without a default it would land on the
    "will not guess" dead-end. The newcomer default applies: free, PRODUCT-ready
    via the payment step's $0 path, upgradeable later.
    """
    row, created = _ensure(user, source=provider or "social")
    if created:
        # This path never renders the e-mail code page, where the old
        # browser-side ``sign_up`` call lived — so it was never counted.
        _track_signup(user, method=provider or "social")
    if not row.pricing_id:
        row.pricing_id = "subscription-free"
        row.save(update_fields=["pricing_id", "updated_at"])
    return row


def mark_activated(user, *, pricing_id: str = "") -> Optional[OnboardingState]:
    """A PROVIDER confirmed a subscription: advance PAYMENT -> PRODUCT.

    Called from webhook state only. Never from a browser redirect: the success
    URL is a claim made by the browser, and this transition is the boundary the
    funnel is made of. Idempotent — a replayed webhook re-marks the same row and
    does not reset ``activated_at``.
    """
    row = state_for(user)
    if row is None:
        return None
    if row.step == PRODUCT:
        return row
    row.step = PRODUCT
    if pricing_id:
        row.pricing_id = pricing_id
    row.activated_at = timezone.now()
    row.save(update_fields=["step", "pricing_id", "activated_at", "updated_at"])
    logger.info("Onboarding activated for %s (pricing_id=%r)", user.pk, pricing_id)
    return row


def deployment_can_take_a_payment() -> bool:
    """Whether ANY account in this deployment can satisfy the funnel's rule.

    The honest escape valve, stated once and in one place. When the provider is
    unconfigured no card can be entered by anybody, so a gate that demanded one
    would not be a boundary — it would be a permanent lockout of every account
    that signs up, which is worse than the bug it fixes. The requirement is
    therefore SUSPENDED rather than silently passed: the payment step still
    renders its ``not_open`` state and says activation is waiting.
    """
    try:
        from apps.infra.public_app.services.billing_provider import (
            card_registration_is_open,
        )
    except Exception:  # pragma: no cover - import-cycle guard
        return False
    return bool(card_registration_is_open())


def payment_required(user) -> bool:
    """THE product gate's single question — the one function middleware asks.

    True only when BOTH hold: the authority says this account still owes a
    payment method, AND the deployment can actually take one. An account with no
    authority row (existing users, staff, everything pre-funnel) is never gated:
    the gate is scoped to the funnel it belongs to.
    """
    if step_for(user) != PAYMENT:
        return False
    if _is_guest(user):
        # A guest uses only a project someone else shared and is billed
        # nothing; its own gate is project_app's GuestAccessMiddleware.
        return False
    return deployment_can_take_a_payment()


def _is_guest(user) -> bool:
    from apps.infra.project_app.services.guest_access import is_guest

    return is_guest(user)


def next_url(user) -> str:
    """Where this account must go right now — the funnel's one redirect policy.

    Shared by the OTP success handler and the social adapter (blocker 7), so the
    two doors cannot diverge again. Outside the funnel it is the ordinary
    post-login destination.
    """
    from django.conf import settings

    from apps.infra.accounts_app.funnel import payment_step_url

    if _is_guest(user):
        from django.urls import reverse

        return reverse("guest_home")
    if step_for(user) == PAYMENT:
        return payment_step_url()
    return getattr(settings, "LOGIN_REDIRECT_URL", "/") or "/"


def resolve_post_login_url(user, unsafe_next=None, request=None) -> str:
    """Post-login destination honoring a login-gate ``?next=`` (B2 beta triage).

    The funnel is still the authority: an account that owes a payment method
    goes to the payment step no matter what ``next`` says. Otherwise a
    same-origin ``next`` is honored so a gate like ``/apps/stats/`` returns
    the user to the app that was requested; anything else (missing, external,
    protocol-relative) falls back to :func:`next_url`'s ordinary destination.

    Validation closes the open redirect the raw ``redirect(request.GET["next"])``
    form previously allowed.
    """
    from django.conf import settings
    from django.utils.http import url_has_allowed_host_and_scheme

    guest = _is_guest(user)
    if step_for(user) == PAYMENT and not guest:
        from apps.infra.accounts_app.funnel import payment_step_url

        return payment_step_url()
    if guest:
        from django.urls import reverse

        default = reverse("guest_home")
    else:
        default = getattr(settings, "LOGIN_REDIRECT_URL", "/") or "/"
    if unsafe_next and request is not None:
        if url_has_allowed_host_and_scheme(
            unsafe_next,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return unsafe_next
    return default
