#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Account management views: email verification, account deletion."""

from __future__ import annotations

import logging

from django.contrib import messages
from django.contrib.auth import authenticate, logout
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from apps.infra.accounts_app.services.account_deletion import (
    AccountDeletionIncomplete,
    AccountDeletionRefused,
    delete_user_account,
)
from apps.infra.llm_app.turn_retention import kept_after_deletion

logger = logging.getLogger(__name__)

#: extra_tags that make a success message visible: global_base.html hides
#: plain success flashes, but "your account is gone" must reach the user.
STICKY = "sticky"


def verify_email(request):
    """Email verification page for account signup."""
    return render(request, "auth_app/email_verification.html")


@login_required
@transaction.non_atomic_requests
def delete_account(request):
    """Delete user account with confirmation."""
    template = "auth_app/delete_account.html"
    if request.method != "POST":
        return render(request, template)

    # The settings-page modal posts only the confirmation text; land on this
    # page (which asks for the password) instead of flashing an error.
    if "password" not in request.POST:
        return render(request, template)

    password = request.POST.get("password", "")
    confirm_text = request.POST.get("confirm_text", "")

    user = authenticate(request, username=request.user.username, password=password)
    if user is None:
        messages.error(request, _("Invalid password. Please try again."))
        return render(request, template)

    expected_text = f"delete {request.user.username}"
    if confirm_text.strip() != expected_text:
        messages.error(
            request,
            _("Please type exactly: delete %(username)s")
            % {"username": request.user.username},
        )
        return render(request, template)

    username = request.user.username
    kept = kept_after_deletion(request.user)
    try:
        record = delete_user_account(request.user, requested_by=request.user)
    except AccountDeletionRefused as refused:
        messages.error(request, str(refused))
        return render(request, template)
    except AccountDeletionIncomplete as incomplete:
        # The account is already deactivated and its credentials revoked;
        # some stored data could not be removed. Say so -- never a silent
        # success -- and leave the retry to the operator (audit record).
        logout(request)
        messages.error(
            request,
            _(
                "Account @%(username)s has been deactivated and signed out, but "
                "some of its data could not be removed yet (reference "
                "#%(reference)s). The removal is recorded and will be "
                "completed; contact support if you need confirmation."
            )
            % {"username": username, "reference": incomplete.record.pk},
        )
        return redirect("public_app:index")

    # logout() flushes the session; messages added after it are stored in the
    # new session and survive the redirect.
    logout(request)
    deleted = _("Account @%(username)s has been permanently deleted.") % {
        "username": username
    }
    messages.success(request, f"{deleted} {kept}".strip(), extra_tags=STICKY)
    logger.info("Account deletion #%s completed by the user", record.pk)
    return redirect("public_app:index")


# EOF
