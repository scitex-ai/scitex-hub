"""Account settings and integrations views."""

from django.contrib import messages
from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET
from django.utils.translation import gettext
from scitex_ui.keymap import keymap_defaults

from apps.infra.accounts_app.keymap_preferences import (
    InvalidKeymapPreference,
    KeymapConflictError,
    bind_shortcut,
    build_shortcut_rows,
    empty_preferences,
    reset_shortcuts,
    unbind_shortcut,
)
from apps.infra.accounts_app.keymap_runtime import effective_keymap
from apps.infra.accounts_app.models import UserProfile
from apps.infra.accounts_app.views.project_health_i18n import project_health_catalog

User = get_user_model()


def mask_token(token):
    """Mask authentication token for display."""
    if not token or len(token) < 8:
        return None
    return f"{token[:4]}...{token[-4:]}"


def handle_change_email(request):
    """Handle email change request."""
    new_email = request.POST.get("new_email", "").strip()
    if not new_email:
        messages.error(request, gettext("Please enter a valid email address."))
        return False

    if User.objects.filter(email=new_email).exclude(pk=request.user.pk).exists():
        messages.error(
            request, gettext("This email is already in use by another account.")
        )
        return False

    # Send verification code to new email
    from apps.infra.auth_app.models import EmailVerification
    from apps.infra.auth_app.pending_signup import consume_resend_budget
    from apps.infra.project_app.services.email_service import EmailService

    # The same per-address mail budget as the signup resend: this form sends
    # mail on every submit.
    if not consume_resend_budget(new_email):
        messages.error(
            request, gettext("Too many codes requested. Please wait and try again.")
        )
        return False

    # Store current email and pending new email in session
    request.session["pending_email_change"] = {
        "current_email": request.user.email,
        "new_email": new_email,
        "user_id": request.user.id,
    }

    # Mint the code on THIS user's row for the target address: the verify
    # endpoint looks the code up by (user, address) for an email change. This
    # used to pass an ``otp_code`` field the model does not have and call a
    # sender that does not exist, so the form failed for everyone.
    verification = EmailVerification.objects.create(user=request.user, email=new_email)
    success, _detail = EmailService.send_otp_email(
        email=new_email,
        otp_code=verification.code,
        verification_type="email_change",
    )
    if not success:
        messages.error(
            request, gettext("We could not send the code. Please try again.")
        )
        return False
    messages.success(
        request,
        gettext("Verification code sent to %(email)s. Please check your inbox.")
        % {"email": new_email},
    )
    request.session["email_change_redirect"] = True
    return True


def handle_change_password(request):
    """Handle password change request."""
    current_password = request.POST.get("current_password", "")
    new_password = request.POST.get("new_password", "")
    confirm_password = request.POST.get("confirm_password", "")

    if not request.user.check_password(current_password):
        messages.error(request, gettext("Current password is incorrect."))
        return False

    if new_password != confirm_password:
        messages.error(request, gettext("New passwords do not match."))
        return False

    if len(new_password) < 8:
        messages.error(request, gettext("Password must be at least 8 characters long."))
        return False

    request.user.set_password(new_password)
    request.user.save()
    update_session_auth_hash(request, request.user)  # Keep user logged in
    messages.success(request, gettext("Password updated successfully!"))
    return True


@login_required
def account_settings(request):
    """Redirect to unified profile settings page."""
    return redirect("accounts_app:profile_edit")


@login_required
def keyboard_shortcuts(request):
    """Search and persist global shortcuts from the published command catalog."""
    profile = getattr(request.user, "profile", None)
    if profile is None:
        profile, _ = UserProfile.objects.get_or_create(user=request.user)

    if request.method == "POST":
        action = request.POST.get("action", "")
        scope = request.POST.get("scope", "global")
        command_id = request.POST.get("command_id", "")
        catalog = keymap_defaults()
        try:
            if action == "bind":
                updated = bind_shortcut(
                    profile.keymap_preferences,
                    scope,
                    command_id,
                    request.POST.get("sequence", ""),
                    catalog=catalog,
                )
            elif action == "unbind":
                updated = unbind_shortcut(
                    profile.keymap_preferences,
                    scope,
                    command_id,
                    catalog=catalog,
                )
            elif action == "reset":
                updated = reset_shortcuts(
                    profile.keymap_preferences,
                    scope=scope,
                    command_id=command_id,
                    catalog=catalog,
                )
            elif action == "reset_all":
                updated = reset_shortcuts(profile.keymap_preferences)
            else:
                raise InvalidKeymapPreference(f"Unknown shortcut action: {action!r}")
        except (InvalidKeymapPreference, KeymapConflictError) as error:
            messages.error(request, str(error))
        else:
            profile.keymap_preferences = updated
            profile.save(update_fields=["keymap_preferences", "updated_at"])
            messages.success(request, gettext("Keyboard shortcuts updated."))
        return redirect("accounts_app:keyboard_shortcuts")

    query = request.GET.get("q", "")
    return render(
        request,
        "accounts_app/keyboard_shortcuts.html",
        {
            "user": request.user,
            "query": query,
            "shortcut_rows": build_shortcut_rows(
                keymap_defaults(), profile.keymap_preferences, query=query
            ),
        },
    )


@require_GET
def keymap_api(request):
    """Serve the shell runtime's resolved keymap as JSON.

    Authenticated users get their Settings overrides merged over the
    published command catalog (same resolution as the settings page, so the
    browser can never disagree with it); anonymous visitors get the
    defaults. Read-only: never creates a profile row.
    """
    preferences = empty_preferences()
    if request.user.is_authenticated:
        profile = getattr(request.user, "profile", None)
        if profile is not None:
            preferences = profile.keymap_preferences or empty_preferences()
    return JsonResponse({"commands": effective_keymap(preferences)})


@login_required
def repository_health(request):
    """Project Health inline settings page."""
    return render(
        request,
        "accounts_app/repository_health.html",
        {
            "username": request.user.username,
            "project_health_i18n": project_health_catalog(),
        },
    )


@login_required
def git_integrations(request):
    """Git Platform Integration settings page."""
    profile, _ = UserProfile.objects.get_or_create(user=request.user)

    if request.method == "POST":
        # Update Git platform tokens
        github_token = request.POST.get("github_token", "").strip()
        gitlab_token = request.POST.get("gitlab_token", "").strip()
        bitbucket_token = request.POST.get("bitbucket_token", "").strip()

        if github_token:
            profile.github_token = github_token
        if gitlab_token:
            profile.gitlab_token = gitlab_token
        if bitbucket_token:
            profile.bitbucket_token = bitbucket_token

        # Update Git hosting profiles (public usernames)
        profile.github_profile = request.POST.get("github_profile", "").strip()
        profile.gitlab_profile = request.POST.get("gitlab_profile", "").strip()
        profile.bitbucket_profile = request.POST.get("bitbucket_profile", "").strip()

        profile.save()
        messages.success(
            request, gettext("Git platform integrations updated successfully!")
        )
        return redirect("accounts_app:git_integrations")

    context = {
        "profile": profile,
        "github_token_masked": (
            mask_token(profile.github_token) if profile.github_token else None
        ),
        "gitlab_token_masked": (
            mask_token(profile.gitlab_token) if profile.gitlab_token else None
        ),
        "bitbucket_token_masked": (
            mask_token(profile.bitbucket_token) if profile.bitbucket_token else None
        ),
    }
    return render(request, "accounts_app/git_integrations.html", context)
