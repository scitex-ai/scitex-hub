#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Account management views: email verification, account deletion."""

from __future__ import annotations

import logging
from email.utils import parseaddr

from django.conf import settings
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

logger = logging.getLogger(__name__)

#: extra_tags that make a success message visible: global_base.html hides
#: plain success flashes, but "your account is gone" must reach the user.
STICKY = "sticky"


def verify_email(request):
    """The page the code from the mail is entered on.

    A POST corrects the address of a sign-up made in this browser. Whatever it
    finds, the answer is the page for the typed address: that an address is
    taken, or that there is no such sign-up, is not said.
    """
    from config import branding

    from ..forms import SignupAddressForm
    from ..mail_delivery import is_down
    from ..mail_domain import suggestion_for
    from ..models import CODE_VALIDITY
    from ..pending_signup import (
        RESEND_WAIT_SECONDS,
        claim_send,
        consume_resend_budget,
        seconds_to_wait,
    )
    from ..signup_address import change_address
    from .authentication import _send_pending_signup_code, _verify_page

    email = (request.GET.get("email") or "").strip()
    change = request.session.get("pending_email_change") or {}
    of_an_account = bool(email) and change.get("new_email") == email
    form = SignupAddressForm()
    if request.method == "POST" and not of_an_account:
        form = SignupAddressForm(request.POST)
        if form.is_valid():
            new = form.cleaned_data["email"]
            may_send = claim_send(new) and consume_resend_budget(new)
            user = change_address(request, new)
            if user is not None and may_send:
                _send_pending_signup_code(request, user, new, logger)
            return redirect(_verify_page(new))
    return render(
        request,
        "auth_app/email_verification.html",
        {
            "email": email,
            "sender": parseaddr(settings.DEFAULT_FROM_EMAIL or "")[1]
            or branding.NOREPLY_EMAIL,
            "minutes": int(CODE_VALIDITY.total_seconds() // 60),
            "wait_now": seconds_to_wait(email) if email else 0,
            "wait_seconds": RESEND_WAIT_SECONDS,
            "of_an_account": of_an_account,
            "address_form": form,
            "suggestion": "" if of_an_account else suggestion_for(email),
            "mail_is_down": is_down(),
        },
    )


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
    messages.success(
        request,
        _("Account @%(username)s has been permanently deleted.")
        % {"username": username},
        extra_tags=STICKY,
    )
    logger.info("Account deletion #%s completed by the user", record.pk)
    return redirect("public_app:index")


# EOF
