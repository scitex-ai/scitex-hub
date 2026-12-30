"""Profile management views."""

from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.translation import gettext

from apps.infra.accounts_app.models import UserProfile
from apps.infra.project_app.models.repository.project import member_of_q
from apps.user_pictures import NotAPicture, profile_picture, why_not


def calculate_storage_usage(user):
    """The bytes the storage quota counts for ``user`` (one measurement:
    ``spend_app.services.storage_scan``), so the profile shows what is enforced."""
    from apps.infra.spend_app.services.storage_scan import user_storage_bytes

    try:
        return user_storage_bytes(user)
    except OSError:
        return 0


def human_readable_size(bytes_size):
    """Convert bytes to human-readable format."""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if bytes_size < 1024.0:
            return f"{bytes_size:.1f} {unit}"
        bytes_size /= 1024.0
    return f"{bytes_size:.1f} PB"


def gather_resource_statistics(user):
    """Gather comprehensive resource allocation statistics."""
    from apps.infra.project_app.models import Project, RemoteCredential
    from apps.workspace.console_app.models import ProjectService

    # Project statistics
    total_projects = Project.objects.filter(owner=user).count()
    local_projects = Project.objects.filter(owner=user, project_type="local").count()
    remote_projects = Project.objects.filter(owner=user, project_type="remote").count()

    # Remote credentials
    remote_credentials_count = RemoteCredential.objects.filter(
        user=user, is_active=True
    ).count()

    # Active services (TensorBoard, Jupyter, etc.)
    active_services = ProjectService.objects.filter(
        user=user, status__in=["starting", "running"]
    ).count()

    # SSH keys count. Two sources, not one relation with a key_type split:
    # - workspace keys are user-uploaded WorkspaceSSHKey rows
    #   (related_name="workspace_ssh_keys"; key_type there is the algorithm,
    #   e.g. rsa/ed25519, never "workspace"/"git");
    # - the git key is the single server-generated UserProfile.ssh_public_key.
    workspace_ssh_keys = user.workspace_ssh_keys.count()
    profile = UserProfile.objects.filter(user=user).first()
    git_ssh_keys = 1 if profile is not None and profile.ssh_public_key else 0
    total_ssh_keys = workspace_ssh_keys + git_ssh_keys

    # Storage usage
    total_storage_bytes = calculate_storage_usage(user)
    storage_used = human_readable_size(total_storage_bytes)

    # Collaborations
    total_collaborations = Project.objects.filter(member_of_q(user)).distinct().count()

    return {
        "total_projects": total_projects,
        "local_projects": local_projects,
        "remote_projects": remote_projects,
        "remote_credentials": remote_credentials_count,
        "active_services": active_services,
        "total_ssh_keys": total_ssh_keys,
        "workspace_ssh_keys": workspace_ssh_keys,
        "git_ssh_keys": git_ssh_keys,
        "storage_used": storage_used,
        "storage_bytes": total_storage_bytes,
        "total_collaborations": total_collaborations,
    }


@login_required
def profile_view(request):
    """User profile view."""
    profile, created = UserProfile.objects.get_or_create(user=request.user)

    resources = gather_resource_statistics(request.user)

    context = {
        "profile": profile,
        "resources": resources,
    }

    return render(request, "accounts_app/profile.html", context)


@login_required
def profile_edit(request):
    """Edit user profile and account settings (unified page)."""
    from apps.infra.accounts_app.views.settings_views import (
        handle_change_email,
        handle_change_password,
    )

    profile, _ = UserProfile.objects.get_or_create(user=request.user)

    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "change_email":
            if handle_change_email(request):
                # The code page reads the address from the query; without it the
                # page sent the reader to signup instead of the code boxes.
                pending = request.session["pending_email_change"]["new_email"]
                return redirect(
                    "/auth/verify-email/?"
                    + urlencode({"type": "email_change", "email": pending})
                )
        elif action == "change_password":
            handle_change_password(request)
        else:
            # Profile data update (email handled separately via OTP flow)
            request.user.first_name = request.POST.get("first_name", "").strip()
            request.user.last_name = request.POST.get("last_name", "").strip()
            request.user.save()

            profile.bio = request.POST.get("bio", "").strip()
            profile.location = request.POST.get("location", "").strip()
            profile.timezone = request.POST.get("timezone", "").strip() or "UTC"
            profile.institution = request.POST.get("institution", "").strip()
            profile.website = request.POST.get("website", "").strip()
            profile.orcid = request.POST.get("orcid", "").strip()
            profile.google_scholar = request.POST.get("google_scholar", "").strip()
            profile.twitter = request.POST.get("twitter", "").strip()

            if "avatar" in request.FILES:
                try:
                    profile.avatar = profile_picture(request.FILES["avatar"])
                except NotAPicture as exc:
                    messages.error(request, why_not(exc))

            profile.save()
            messages.success(request, gettext("Profile updated successfully!"))

        return redirect("accounts_app:profile_edit")

    from apps.infra.auth_app.email_status import has_verified_email

    context = {
        "profile": profile,
        "user": request.user,
        # Unproven address: the email section offers to send a code to it.
        "email_unverified": not has_verified_email(request.user),
    }
    return render(request, "accounts_app/profile_edit.html", context)


@login_required
def appearance_settings(request):
    """Appearance settings page (GitHub-style /settings/appearance)."""
    context = {
        "user": request.user,
    }
    return render(request, "accounts_app/appearance_settings.html", context)


@login_required
def privacy_settings(request):
    """Privacy & analytics settings page."""
    profile = request.user.profile
    if request.method == "POST":
        profile.analytics_opt_out = request.POST.get("analytics_opt_out") == "on"
        profile.show_email = request.POST.get("show_email") == "on"
        profile.save(update_fields=["analytics_opt_out", "show_email"])
        from django.contrib import messages

        messages.success(request, gettext("Privacy settings updated."))
        from django.shortcuts import redirect

        return redirect("accounts_app:privacy_settings")
    context = {
        "user": request.user,
        "profile": profile,
    }
    return render(request, "accounts_app/privacy_settings.html", context)
