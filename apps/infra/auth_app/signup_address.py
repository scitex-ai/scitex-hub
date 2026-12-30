#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The address of a sign-up that is not finished: change it, or finish it by Google.

Two people can stand behind an unfinished sign-up: whoever filled in the form,
and whoever owns the mailbox. Until the code is entered nothing says that they
are the same person. So:

* only the BROWSER that filled in the form may change the address
  (:func:`change_address`, by the session it did it in), and the new address is
  as unproven as the old one was;
* somebody who comes through a provider that VERIFIED the address owns the
  mailbox, and gets an account without a code. It is a NEW account under the
  chosen name: the unfinished one is deleted (:func:`make_way_for_owner`), and
  with it whatever its sender may have left, the password first of all. A list
  of things to clean would miss the next one that somebody adds.
"""

from __future__ import annotations

import logging

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction

from .models import EmailVerification, PendingSignup

logger = logging.getLogger(__name__)

_SESSION_KEY = "signup_user"
_CHANGES_KEY = "signup_address_changes"
#: Address changes one browser may make; each sends one mail.
MAX_CHANGES = 5


def remember_signup(request, user) -> None:
    """This browser made ``user``; it may correct the address until it is proven."""
    request.session[_SESSION_KEY] = user.pk


def started_here(request) -> User | None:
    """The unfinished sign-up this browser made, or ``None``."""
    pk = request.session.get(_SESSION_KEY)
    if pk is None:
        return None
    return User.objects.filter(
        pk=pk, is_active=False, pending_signup__isnull=False
    ).first()


def change_address(request, email: str) -> User | None:
    """Move this browser's unfinished sign-up to ``email``; ``None`` if it cannot.

    The caller answers the same either way: that an address is taken is nobody's
    business (pending_signup, I4).
    """
    user = started_here(request)
    if user is None:
        return None
    if user.email.lower() == email.lower():
        return user
    changes = request.session.get(_CHANGES_KEY, 0)
    if changes >= MAX_CHANGES:
        return None
    try:
        with transaction.atomic():
            locked = (
                User.objects.select_for_update()
                .filter(pk=user.pk, is_active=False, pending_signup__isnull=False)
                .first()
            )
            if locked is None or User.objects.filter(email__iexact=email).exists():
                return None
            locked.email = email
            locked.save(update_fields=["email"])
            PendingSignup.objects.filter(user=locked).update(email=email)
            EmailVerification.objects.filter(user=locked, is_verified=False).delete()
    except IntegrityError:
        return None
    request.session[_CHANGES_KEY] = changes + 1
    return locked


def _never_used(user) -> bool:
    """Nobody has proven the address of ``user`` or been signed in as it."""
    from allauth.account.models import EmailAddress
    from allauth.socialaccount.models import SocialAccount

    from apps.infra.project_app.models import Project

    return not (
        user.last_login is not None
        or EmailVerification.objects.filter(user=user, is_verified=True).exists()
        or EmailAddress.objects.filter(user=user, verified=True).exists()
        or SocialAccount.objects.filter(user=user).exists()
        or Project.objects.filter(owner=user, is_home=False).exists()
    )


def make_way_for_owner(user, email: str) -> str:
    """Delete an unfinished sign-up for ``email``; the user name it had, or ``""``.

    For the owner of the mailbox, whom a provider has just verified. ``""`` means
    that ``user`` stays as it is and the ordinary linking rules hold: an account
    an administrator switched off is inactive too, and one that was ever proven
    or used belongs to somebody.
    """
    with transaction.atomic():
        locked = (
            User.objects.select_for_update()
            .filter(pk=user.pk, is_active=False, pending_signup__email__iexact=email)
            .first()
        )
        if locked is None or not _never_used(locked):
            return ""
        username = locked.username
        locked.delete()
    logger.info("Unfinished sign-up %s made way for the owner of its address", user.pk)
    return username


# EOF
