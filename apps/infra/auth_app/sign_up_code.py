#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Which code goes into the next mail, and which ones it leaves behind."""

from __future__ import annotations

from django.utils import timezone

from .models import CODE_VALIDITY, MAX_CODE_ATTEMPTS, EmailVerification


def code_to_send(user, email: str):
    """``(verification, minted)``: the code to put into the next mail.

    A code in the first half of its life is sent AGAIN rather than replaced:
    mails overtake each other and wait in spam folders, so whichever mail is
    opened holds the right code. Sending it again changes nothing about it:
    neither its end nor its wrong guesses. Later than that, or burned, there is
    a new one.
    """
    current = (
        EmailVerification.objects.filter(
            user=user,
            email__iexact=email,
            is_verified=False,
            expires_at__gt=timezone.now() + CODE_VALIDITY / 2,
            attempts__lt=MAX_CODE_ATTEMPTS,
        )
        .order_by("-created_at")
        .first()
    )
    if current is not None:
        return current, False
    return EmailVerification.objects.create(user=user, email=email), True


def minutes_left(verification) -> int:
    """What the mail says about how long its code works."""
    left = (verification.expires_at - timezone.now()).total_seconds()
    return max(1, round(left / 60))


def code_was_sent(verification) -> None:
    """The mail is out: its code is the only one from now on."""
    EmailVerification.objects.filter(
        user_id=verification.user_id,
        email__iexact=verification.email,
        is_verified=False,
    ).exclude(pk=verification.pk).delete()


# EOF
