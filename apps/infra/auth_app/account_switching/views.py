"""Linked-accounts page, link / unlink, and the switch the header menu posts.

All state changes are POST with Django's CSRF check (no exemption here), and
every view requires a signed-in session.
"""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST

from . import service
from .second_factor import second_factor_required

HOME_URL = "/apps/"
PAGE_TEMPLATE = "auth_app/linked_accounts.html"
REAUTH_TEMPLATE = "auth_app/account_switch_reauth.html"


def _page(request, status: int = 200, **extra):
    context = {
        "linked": service.linked_accounts(request.user),
        "max_links": service.MAX_LINKS,
        "current_needs_code": second_factor_required(request.user),
        **extra,
    }
    return render(request, PAGE_TEMPLATE, context, status=status)


@login_required
@require_GET
def linked_accounts_page(request):
    return _page(request)


@login_required
@require_POST
def link_account(request):
    post = request.POST
    try:
        other = service.link_accounts(
            request,
            current_password=post.get("current_password", ""),
            current_code=post.get("current_code", ""),
            username=post.get("username", ""),
            password=post.get("password", ""),
            code=post.get("code", ""),
        )
    except service.SwitchRefused as refusal:
        messages.error(request, str(refusal))
        return _page(request, status=400, username=post.get("username", ""))
    messages.success(
        request, _("Linked @%(username)s.") % {"username": other.get_username()}
    )
    return redirect("auth_app:linked_accounts")


@login_required
@require_POST
def unlink_account(request):
    if service.unlink_account(request, request.POST.get("account")):
        messages.success(request, _("Account unlinked."))
    return redirect("auth_app:linked_accounts")


@login_required
@require_POST
def switch_account(request):
    post = request.POST
    try:
        target = service.switch_account(
            request,
            post.get("account"),
            password=post.get("password", ""),
            code=post.get("code", ""),
        )
    except service.NeedsReauthentication as ask:
        return render(
            request,
            REAUTH_TEMPLATE,
            {
                "target": ask.target,
                "needs_code": second_factor_required(ask.target),
            },
        )
    except service.SwitchRefused as refusal:
        messages.error(request, str(refusal))
        return redirect("auth_app:linked_accounts")
    messages.success(
        request, _("Switched to @%(username)s.") % {"username": target.get_username()}
    )
    # Pages are per account; start from Home rather than a page of the
    # previous account's project.
    return redirect(HOME_URL)
