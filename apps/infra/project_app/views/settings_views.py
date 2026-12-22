"""
Settings Views
Handles project settings and configuration.
"""

import logging

from django.core.exceptions import ValidationError
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from apps.infra.project_app.models import Project, ProjectInvitation, ProjectMembership

logger = logging.getLogger(__name__)


def _collaborator_cap_message(project) -> str:
    """The refusal text when inviting would pass the collaborator cap, else ''."""
    from apps.infra.spend_app.services import gate

    try:
        gate.check_collaborator_quota(project, pending_invites=True)
    except gate.Refused as exc:
        return exc.message
    return ""


def _rename(request, project, new_name):
    """Rename from the General form; a redirect to answer with, or None."""
    from apps.infra.project_app.services import project_rename

    here = ("project_app:settings", project.owner.username, project.slug)
    if not project_rename.may_rename(request.user, project):
        messages.error(request, _("Only the owner or staff may rename a project."))
        return redirect(here[0], username=here[1], slug=here[2])
    moves = project_rename.slug_for(new_name) != project.slug
    if moves and request.POST.get("rename_confirmed") != "1":
        messages.error(request, _("Confirm the rename to change the project's URL."))
        return redirect(here[0], username=here[1], slug=here[2])
    try:
        result = project_rename.rename_project(project, new_name, request.user)
    except (project_rename.RenameRefused, project_rename.RenameFailed) as exc:
        messages.error(request, str(exc))
        return redirect(here[0], username=here[1], slug=here[2])
    if result["old_slug"] != result["slug"]:
        messages.success(
            request,
            _("Renamed. The old URL /%(old)s/ now redirects here.")
            % {"old": f"{project.owner.username}/{result['old_slug']}"},
        )
        return redirect(
            "project_app:settings", username=project.owner.username, slug=project.slug
        )
    return None


def _update_environment(request, project) -> None:
    """Switch the project's image version (Settings, Environment)."""
    from apps.infra.project_app.services import agent_environment
    from apps.infra.project_app.services.file_changes import project_root

    version = request.POST.get("image_version", "")
    if not version:  # the shared image of a project without a version: as it was
        messages.info(request, _("The image version was not changed."))
        return
    try:
        agent_environment.choose_image_version(project_root(project) or "", version)
    except agent_environment.ImageVersionRefused as exc:
        messages.error(request, str(exc))
        return
    messages.success(
        request, _("This project now runs on %(id)s.") % {"id": version}
    )


def _environment_context(project) -> dict:
    """The Environment section: the kept versions and what the project runs on."""
    from apps.infra.project_app.services import agent_environment
    from apps.infra.project_app.services.file_changes import project_root
    from apps.workspace.console_app.services.user_workspace import (
        WorkspaceUnavailable,
    )

    root = project_root(project)
    versions = agent_environment.version_choices(root)
    try:
        shown = agent_environment.image_label(agent_environment.project_image(root))
    except WorkspaceUnavailable as exc:
        shown = exc.reason
    return {
        "image_versions": versions,
        "image_selected": any(v["selected"] for v in versions),
        "image_shown": shown,
    }


@login_required
def project_settings(request, username, slug):
    """GitHub-style repository settings page"""
    logger.info(
        f"[Settings VIEW] ===== ENTERED ===== Method: {request.method}, User: {request.user.username if request.user.is_authenticated else 'Visitor'}, Path: {request.path}"
    )

    user = get_object_or_404(User, username=username)
    project = get_object_or_404(Project, slug=slug, owner=user)

    # Only project owner can access settings
    if project.owner != request.user:
        messages.error(request, "You don't have permission to access settings.")
        return redirect("project_app:detail", username=username, slug=slug)

    if request.method == "POST":
        action = request.POST.get("action")
        logger.info("[Settings POST] ===== POST RECEIVED =====")
        logger.info(f"[Settings POST] Action: '{action}'")
        logger.info(f"[Settings POST] User: {request.user.username}")
        logger.info(f"[Settings POST] Project: {project.slug}")
        logger.info(f"[Settings POST] All POST keys: {list(request.POST.keys())}")
        logger.info(
            f"[Settings POST] collaborator_username: {request.POST.get('collaborator_username')}"
        )
        logger.info(
            f"[Settings POST] collaborator_role: {request.POST.get('collaborator_role')}"
        )

        if action == "update_general":
            # Update basic project info. The repository name becomes a
            # filesystem path component (.../users/<user>/<name>), so it MUST
            # pass the same containment validation as project creation —
            # otherwise an owner can rename to '../../users/victim/proj' and
            # escape their jail (path traversal / cross-tenant). The create
            # paths call Project.validate_repository_name(); the rename path
            # historically did not. See sec-nonclass-pathinjection-triage.
            new_name = request.POST.get("name", "")
            is_valid, error_message = Project.validate_repository_name(new_name)
            if not is_valid:
                messages.error(request, error_message)
                return redirect("project_app:settings", username=username, slug=slug)
            project.description = request.POST.get("description", "").strip()
            project.save(update_fields=["description", "updated_at"])
            if new_name != project.name:
                # A real rename: URL, Gitea repository and directory move
                # together (services/project_rename.py). A changed URL is
                # confirmed in the page first (settings.ts), and checked here.
                renamed = _rename(request, project, new_name)
                if renamed is not None:
                    return renamed
            messages.success(request, "General settings updated successfully")

        elif action == "update_visibility":
            # Update visibility
            new_visibility = request.POST.get("visibility")
            if new_visibility in ["public", "private"]:
                from apps.infra.project_app.services.publish_check import (
                    KeysInProject,
                )

                project.visibility = new_visibility
                project.keys_are_not_real = bool(request.POST.get("keys_are_not_real"))
                try:
                    project.save()
                except ValidationError as refused:
                    messages.error(request, " ".join(refused.messages))
                    if isinstance(refused, KeysInProject):
                        # The page then offers "these are not real keys".
                        request.session["keys_found_in"] = project.pk
                else:
                    request.session.pop("keys_found_in", None)
                    messages.success(
                        request,
                        f"Repository visibility updated to {new_visibility}",
                    )

        elif action == "update_environment":
            _update_environment(request, project)

        elif action == "add_collaborator":
            # Send invitation to collaborator
            from apps.infra.project_app.services.email_service import EmailService

            collaborator_username = request.POST.get(
                "collaborator_username", ""
            ).strip()
            collaborator_role = request.POST.get("collaborator_role", "collaborator")

            # Map role to permission_level
            role_permission_map = {
                "viewer": "read",
                "collaborator": "write",
                "admin": "admin",
            }
            permission_level = role_permission_map.get(collaborator_role, "write")

            if collaborator_username:
                try:
                    collaborator = User.objects.get(username=collaborator_username)

                    # Check if already a collaborator
                    if ProjectMembership.objects.filter(
                        project=project, user=collaborator
                    ).exists():
                        messages.warning(
                            request,
                            f"{collaborator_username} is already a collaborator",
                        )
                    elif collaborator == project.owner:
                        messages.warning(
                            request,
                            "Repository owner is already a collaborator",
                        )
                    elif ProjectInvitation.objects.filter(
                        project=project, invited_user=collaborator, status="pending"
                    ).exists():
                        messages.warning(
                            request,
                            f"Invitation already sent to {collaborator_username}",
                        )
                    elif _collaborator_cap_message(project):
                        messages.error(request, _collaborator_cap_message(project))
                    else:
                        # Create invitation
                        try:
                            invitation = ProjectInvitation.objects.create(
                                project=project,
                                invited_user=collaborator,
                                invited_by=request.user,
                                role=collaborator_role,
                                permission_level=permission_level,
                            )
                            logger.info(
                                f"Created invitation: {invitation.id} for {collaborator_username}"
                            )

                            # Send email notification if user has email
                            if collaborator.email:
                                try:
                                    email_service = EmailService()
                                    accept_url = request.build_absolute_uri(
                                        f"/invitations/{invitation.token}/accept/"
                                    )
                                    decline_url = request.build_absolute_uri(
                                        f"/invitations/{invitation.token}/decline/"
                                    )

                                    sent, detail = email_service.send_email(
                                        to_email=collaborator.email,
                                        subject=f"{request.user.username} invited you to collaborate on {project.name}",
                                        html_content=f"""
                                        <h2>You've been invited to collaborate!</h2>
                                        <p><strong>{request.user.username}</strong> has invited you to collaborate on the project <strong>{project.name}</strong>.</p>
                                        <p><strong>Role:</strong> {collaborator_role.title()} ({permission_level})</p>
                                        <p><a href="{accept_url}" style="display: inline-block; padding: 12px 24px; background: #10b981; color: white; text-decoration: none; border-radius: 6px; font-weight: 600;">Accept Invitation</a></p>
                                        <p><a href="{decline_url}" style="color: #6b7280;">Decline</a></p>
                                        <p style="color: #6b7280; font-size: 12px; margin-top: 24px;">This invitation expires in 7 days.</p>
                                        """,
                                        plain_content=f"{request.user.username} invited you to collaborate on {project.name}. Visit {accept_url} to accept.",
                                    )
                                    if not sent:
                                        raise RuntimeError(detail)
                                    logger.info(
                                        f"Sent invitation email to {collaborator.email}"
                                    )
                                    messages.success(
                                        request,
                                        f"✓ Invitation sent to {collaborator_username}! They'll receive an email at {collaborator.email}",
                                    )
                                except Exception as e:
                                    logger.error(
                                        f"Failed to send invitation email to {collaborator.email}: {e}",
                                        exc_info=True,
                                    )
                                    messages.warning(
                                        request,
                                        f"Invitation created for {collaborator_username}, but email failed. They can check /invitations/",
                                    )
                            else:
                                # No email - just notify
                                logger.warning(
                                    f"User {collaborator_username} has no email address"
                                )
                                messages.success(
                                    request,
                                    f"✓ Invitation created for {collaborator_username} (they have no email set - they can check /invitations/)",
                                )
                        except Exception as e:
                            logger.error(
                                f"Failed to create invitation: {e}", exc_info=True
                            )
                            messages.error(request, f"Failed to create invitation: {e}")

                except User.DoesNotExist:
                    messages.error(request, f'User "{collaborator_username}" not found')
            else:
                messages.error(request, "Please enter a username")

        elif action == "delete_repository":
            # Delete repository
            project_name = project.name
            project.delete()
            messages.success(request, f'Repository "{project_name}" has been deleted')
            return redirect(f"/{request.user.username}/")

        return redirect("project_app:settings", username=username, slug=slug)

    from apps.infra.project_app.models.projects.guest import (
        DEFAULT_ACCESS_DAYS,
        MAX_ACCESS_DAYS,
        MIN_ACCESS_DAYS,
    )

    guest_invites = list(
        project.guest_invites.select_related("accepted_by").order_by("-created_at")[:50]
    )
    for invite in guest_invites:
        invite.shown_status = invite.display_status()
    guest_groups = [
        {
            "key": "access",
            "title": _("People with access"),
            "invites": [i for i in guest_invites if i.shown_status == "accepted"],
        },
        {
            "key": "pending",
            "title": _("Pending invites"),
            "invites": [i for i in guest_invites if i.shown_status == "pending"],
        },
        {
            "key": "ended",
            "title": _("Ended"),
            "invites": [
                i for i in guest_invites if i.shown_status in ("expired", "revoked")
            ][:10],
        },
    ]
    context = {
        "project": project,
        "guest_invites": guest_invites,
        "guest_groups": guest_groups,
        # The raw invite link exists only here, once, right after creation.
        "guest_new_link": request.session.pop("guest_new_link", None),
        "guest_days_default": DEFAULT_ACCESS_DAYS,
        "guest_days_min": MIN_ACCESS_DAYS,
        "guest_days_max": MAX_ACCESS_DAYS,
        **_environment_context(project),
    }
    return render(request, "project_app/projects/settings.html", context)


# EOF
