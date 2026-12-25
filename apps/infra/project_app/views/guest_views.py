"""Guest access views: the owner's invite/revoke action and the guest's pages.

See apps/infra/project_app/services/guest_access.py for the design.
"""

from __future__ import annotations

import logging
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from apps.infra.project_app.models import GuestInvite, ProjectMembership
from apps.infra.project_app.services import guest_access
from apps.infra.project_app.services.guest_access import GuestAccessError

logger = logging.getLogger(__name__)

#: Session key holding the invite a not-yet-signed-up visitor is redeeming.
SESSION_PENDING_INVITE = "guest_pending_invite"


def _hygiene(response):
    """No caching, no indexing, and no Referer leak of the token in the URL.

    ``same-origin``, not ``no-referrer``: with ``no-referrer`` the browser sends
    ``Origin: null`` on the page's own accept POST and Django's CSRF origin
    check refuses it (dev walk, 2026-12-12). ``same-origin`` still keeps the
    token-bearing URL away from every third-party origin the page loads.
    """
    response["Cache-Control"] = "no-store"
    response["X-Robots-Tag"] = "noindex, nofollow"
    response["Referrer-Policy"] = "same-origin"
    return response


def _invite_url(token: str) -> str:
    return reverse("guest_invite", kwargs={"token": token})


# ---------------------------------------------------------------------------
# owner side
# ---------------------------------------------------------------------------


@login_required
@require_POST
def project_guests(request, username, slug):
    """Invite a guest or revoke one (who manages it); back to Settings > Guests."""
    from apps.infra.project_app.utils.project_lookup import get_project_by_owner_slug

    project = get_project_by_owner_slug(username, slug)
    if not project.can_manage(request.user):
        raise Http404("Project not found")
    back = redirect(
        f"{reverse('project_app:settings', kwargs={'username': username, 'slug': slug})}#guests"
    )

    action = request.POST.get("action")
    if action == "invite":
        try:
            invite, raw = guest_access.create_invite(
                project,
                request.user,
                email=request.POST.get("email", ""),
                role=request.POST.get("role", GuestInvite.ROLE_VIEWER),
                access_days=request.POST.get("access_days") or None,
                request=request,
            )
        except GuestAccessError as exc:
            messages.error(request, exc.message)
            return back
        link = request.build_absolute_uri(_invite_url(raw))
        # Shown once to the owner: the raw link stays in the owner's session
        # only until the settings page pops it; the database keeps the digest.
        request.session["guest_new_link"] = link
        if invite.email:
            _send_invite_email(request, invite, link)
        else:
            messages.success(
                request, _("Invite link created. Copy it now; it is shown once.")
            )
        return back

    if action == "revoke":
        invite_id = request.POST.get("invite_id", "")
        invite = (
            GuestInvite.objects.filter(pk=int(invite_id), project=project).first()
            if invite_id.isdigit()
            else None
        )
        if invite is None:
            raise Http404("Invite not found")
        current = invite.display_status()
        if request.POST.get("expected_status") != current:
            # The page was drawn before the guest accepted (or before the
            # invite ended): "Cancel invite" on a now-active guest would
            # silently remove their access. Show the current state instead.
            if current == GuestInvite.STATUS_ACCEPTED:
                who = (
                    invite.accepted_by.username
                    if invite.accepted_by
                    else _("The guest")
                )
                messages.warning(
                    request,
                    _(
                        "%(who)s has just accepted this invite. Nothing was changed; use Remove access to end their access."
                    )
                    % {"who": who},
                )
            else:
                messages.warning(
                    request,
                    _(
                        "This invite changed since the page loaded. Nothing was changed."
                    ),
                )
            return back
        guest_access.revoke_invite(invite, request.user, request=request)
        if current == GuestInvite.STATUS_ACCEPTED:
            messages.success(request, _("Access removed."))
        else:
            messages.success(request, _("Invite cancelled."))
        return back

    messages.error(request, _("Unknown action."))
    return back


def _send_invite_email(request, invite, link):
    """Mail the invite in the language the owner is using."""
    from apps.infra.project_app.services.email_service import EmailService

    inviter = request.user.get_full_name() or request.user.username
    project = invite.project.title or invite.project.name
    days = invite.access_days
    # Owner-controlled text goes into HTML mail: format_html escapes it.
    html_content = format_html(
        '<p>{}</p><p><a href="{}">{}</a></p><p>{}</p>',
        format_html(
            ngettext(
                "{inviter} invited you to <strong>{project}</strong> on SciTeX "
                "as a {role} for {days} day.",
                "{inviter} invited you to <strong>{project}</strong> on SciTeX "
                "as a {role} for {days} days.",
                days,
            ),
            inviter=inviter,
            project=project,
            role=invite.get_role_display().lower(),
            days=days,
        ),
        link,
        _("Open the invite"),
        ngettext(
            "You will sign in or create a free guest account first. "
            "The link works once and expires in %(days)d day.",
            "You will sign in or create a free guest account first. "
            "The link works once and expires in %(days)d days.",
            days,
        )
        % {"days": days},
    )
    sent, detail = EmailService.send_email(
        to_email=invite.email,
        subject=_("%(inviter)s shared a project with you on SciTeX")
        % {"inviter": inviter},
        html_content=html_content,
        plain_content=ngettext(
            "%(inviter)s invited you to %(project)s on SciTeX. Open: %(link)s "
            "(works once, expires in %(days)d day).",
            "%(inviter)s invited you to %(project)s on SciTeX. Open: %(link)s "
            "(works once, expires in %(days)d days).",
            days,
        )
        % {"inviter": inviter, "project": project, "link": link, "days": days},
        purpose="guest_invite",
    )
    if sent:
        messages.success(
            request, _("Invite sent to %(email)s.") % {"email": invite.email}
        )
    else:
        logger.warning("guest invite email not sent: %s", detail)
        messages.warning(
            request, _("Invite created, but the email failed. Copy the link below.")
        )


# ---------------------------------------------------------------------------
# guest side
# ---------------------------------------------------------------------------


def guest_invite(request, token):
    """Review an invite (GET) and accept it (POST). Opening it joins nothing."""
    if not guest_access.token_lookup_allowed(request):
        return _hygiene(
            render(
                request,
                "project_app/guest/invite.html",
                {"state": "rate_limited"},
                status=429,
            )
        )
    invite = guest_access.find_invite(token)
    if invite is None or not invite.is_redeemable():
        # Recorded (replay / guessing evidence), never shown: one answer for
        # unknown, used, revoked and expired, so there is no oracle.
        guest_access.audit(
            "invite_invalid",
            user=request.user,
            project=invite.project if invite else None,
            invite=invite,
            request=request,
        )
        return _hygiene(
            render(
                request,
                "project_app/guest/invite.html",
                {"state": "invalid"},
                status=404,
            )
        )

    if not request.user.is_authenticated:
        return _hygiene(
            render(
                request,
                "project_app/guest/invite.html",
                {
                    "state": "sign_in",
                    # A one-time link IS the credential: whoever holds it may
                    # join, so it may name what it opens. An e-mail invite can
                    # only be redeemed by that address, so a forwarded or
                    # leaked copy tells an anonymous visitor nothing.
                    **({} if invite.email else _invite_facts(invite)),
                    "login_url": f"{reverse('auth_app:signin')}?{urlencode({'next': _invite_url(token)})}",
                    "signup_url": reverse("guest_signup", kwargs={"token": token}),
                },
            )
        )

    email_ok = (
        not invite.email or invite.email == (request.user.email or "").strip().lower()
    )
    if not email_ok:
        guest_access.audit(
            "invite_opened_wrong_account",
            user=request.user,
            invite=invite,
            request=request,
        )
        return _hygiene(
            render(
                request,
                "project_app/guest/invite.html",
                {"state": "not_yours"},
                status=403,
            )
        )

    if request.method == "POST":
        try:
            membership = guest_access.accept_invite(
                invite, request.user, request=request
            )
        except GuestAccessError as exc:
            return _hygiene(
                render(
                    request,
                    "project_app/guest/invite.html",
                    {"state": "error", "error": exc.message},
                    status=400,
                )
            )
        request.session.pop(SESSION_PENDING_INVITE, None)
        return _hygiene(redirect(membership.project.get_absolute_url()))

    return _hygiene(
        render(
            request,
            "project_app/guest/invite.html",
            {
                "state": "review",
                **_invite_facts(invite),
                "accept_url": _invite_url(token),
            },
        )
    )


def _invite_facts(invite) -> dict:
    """What the holder of a valid invite link may see before joining.

    The project's display name and the inviter's display name -- never the
    inviter's e-mail address. Shown only for a redeemable invite: invalid,
    used and expired links get one answer with no project facts.
    """
    project, inviter = invite.project, invite.invited_by
    return {
        "project_name": project.title or project.name,
        "inviter_name": inviter.get_full_name() or inviter.username,
        "role": invite.get_role_display(),
        "access_days": invite.access_days,
    }


def guest_signup(request, token):
    """Start the normal signup for this invite; the new account is a guest."""
    if request.user.is_authenticated:
        return _hygiene(redirect(_invite_url(token)))
    if not guest_access.token_lookup_allowed(request):
        return _hygiene(
            render(
                request,
                "project_app/guest/invite.html",
                {"state": "rate_limited"},
                status=429,
            )
        )
    invite = guest_access.find_invite(token)
    if invite is None or not invite.is_redeemable():
        return _hygiene(
            render(
                request,
                "project_app/guest/invite.html",
                {"state": "invalid"},
                status=404,
            )
        )
    request.session[SESSION_PENDING_INVITE] = token
    # Pre-fills the signup form; the invite is still bound to this address.
    request.session["guest_pending_email"] = invite.email
    return _hygiene(redirect(reverse("auth_app:signup")))


@login_required
def guest_home(request):
    """A guest's start page: the shared projects, and the pending invite if any."""
    token = request.session.get(SESSION_PENDING_INVITE)
    if token:
        invite = guest_access.find_invite(token)
        if invite is not None and invite.is_redeemable():
            return _hygiene(redirect(_invite_url(token)))
        request.session.pop(SESSION_PENDING_INVITE, None)

    from django.utils import timezone

    memberships = (
        ProjectMembership.objects.filter(
            user=request.user, expires_at__gt=timezone.now()
        )
        .select_related("project", "project__owner")
        .order_by("expires_at")
    )
    return render(
        request,
        "project_app/guest/home.html",
        {
            "memberships": memberships,
            "is_guest": guest_access.is_guest(request.user),
        },
    )


@login_required
@require_POST
def guest_upgrade(request):
    """Turn a guest into a full account via the normal signup funnel."""
    if not guest_access.is_guest(request.user):
        return redirect("guest_home")
    from apps.infra.accounts_app.models import UserProfile
    from apps.infra.accounts_app.signals import provision_external_accounts
    from apps.infra.auth_app.onboarding import begin_social_signup, next_url

    profile = request.user.profile
    profile.account_type = UserProfile.ACCOUNT_FULL
    profile.save(update_fields=["account_type"])
    # Enter the same funnel a new signup enters (plan choice, payment step).
    begin_social_signup(request.user, provider="guest-upgrade")
    provision_external_accounts(request.user)
    guest_access.audit("account_upgraded", user=request.user, request=request)
    return redirect(next_url(request.user))
