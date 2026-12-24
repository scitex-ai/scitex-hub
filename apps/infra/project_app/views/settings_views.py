"""
Settings Views
Handles project settings and configuration.
"""

import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.html import format_html
from django.utils.translation import gettext as _

from apps.infra.project_app.models import Project, ProjectInvitation, ProjectMembership
from apps.infra.project_app.services import member_roles, project_acts
from apps.infra.project_app.services.failed_answer import told

logger = logging.getLogger(__name__)


def _collaborator_cap_message(project) -> str:
    """The refusal text when inviting would pass the collaborator cap, else ''."""
    from apps.infra.spend_app.services import gate

    try:
        gate.check_collaborator_quota(project, pending_invites=True)
    except gate.Refused as exc:
        return exc.message
    return ""


def _send_invitation_mail(request, invitation):
    """Mail a collaborator invitation, in the language the owner is using."""
    from apps.infra.project_app.services.email_service import EmailService

    link = request.build_absolute_uri(f"/invitations/{invitation.token}/")
    names = {"inviter": request.user.username, "project": invitation.project.name}
    html_content = format_html(
        """
        <h2>{title}</h2>
        <p>{lead}</p>
        <p><strong>{role_label}</strong> {role} ({permission})</p>
        <p><a href="{link}accept/" style="display: inline-block; padding: 12px 24px; background: #10b981; color: white; text-decoration: none; border-radius: 6px; font-weight: 600;">{accept}</a></p>
        <p><a href="{link}decline/" style="color: #6b7280;">{decline}</a></p>
        <p style="color: #6b7280; font-size: 12px; margin-top: 24px;">{expiry}</p>
        """,
        title=_("You've been invited to collaborate!"),
        lead=format_html(
            _(
                "<strong>{inviter}</strong> has invited you to collaborate on "
                "the project <strong>{project}</strong>."
            ),
            **names,
        ),
        role_label=_("Role:"),
        role=invitation.get_role_display(),
        permission=invitation.get_permission_level_display(),
        link=link,
        accept=_("Accept Invitation"),
        decline=_("Decline"),
        expiry=_("This invitation expires in 7 days."),
    )
    return EmailService.send_email(
        to_email=invitation.invited_user.email,
        subject=_("%(inviter)s invited you to collaborate on %(project)s") % names,
        html_content=html_content,
        plain_content=_(
            "%(inviter)s invited you to collaborate on %(project)s. "
            "Visit %(link)s to accept."
        )
        % {**names, "link": f"{link}accept/"},
    )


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
    project_acts.record(
        "image_version_changed", project, request.user, request=request, version=version
    )
    messages.success(request, _("This project now runs on %(id)s.") % {"id": version})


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

    if not project.can_manage(request.user):
        messages.error(request, _("You don't have permission to access settings."))
        return redirect("project_app:detail", username=username, slug=slug)

    if request.method == "POST":
        action = request.POST.get("action")
        if "cancel_invitation" in request.POST:  # the button says which one
            action = "cancel_invitation"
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
            description = request.POST.get("description", "").strip()
            if description != project.description:
                project.description = description
                project.save(update_fields=["description", "updated_at"])
                project_acts.record(
                    "description_changed", project, request.user, request=request
                )
            if new_name != project.name:
                # A real rename: URL, Gitea repository and directory move
                # together (services/project_rename.py). A changed URL is
                # confirmed in the page first (settings.ts), and checked here.
                renamed = _rename(request, project, new_name)
                if renamed is not None:
                    return renamed
            messages.success(request, _("General settings updated successfully"))

        elif action == "update_visibility":
            # Update visibility
            new_visibility = request.POST.get("visibility")
            if new_visibility in ["public", "private"]:
                try:
                    project_acts.change_visibility(
                        project, new_visibility, request.user, request=request
                    )
                except project_acts.ActRefused as refused:
                    messages.error(request, refused.message)
                except ValidationError as refused:
                    messages.error(request, " ".join(refused.messages))
                    if getattr(refused, "code", "") == "keys_in_project":
                        # Every place, and the owner's answer to each.
                        return redirect(
                            "project_app:keys", username=username, slug=slug
                        )
                else:
                    messages.success(
                        request,
                        _("Repository visibility updated to public")
                        if new_visibility == "public"
                        else _("Repository visibility updated to private"),
                    )

        elif action == "update_environment":
            _update_environment(request, project)

        elif action == "cancel_invitation":
            taken_back = member_roles.cancel_invitation(
                project,
                request.POST.get("cancel_invitation", ""),
                request.user,
                request=request,
            )
            if taken_back:
                messages.success(request, _("Invitation cancelled."))
            else:
                messages.warning(request, _("This invitation is no longer waiting."))

        elif action == "add_collaborator":
            # Send invitation to collaborator
            collaborator_username = request.POST.get(
                "collaborator_username", ""
            ).strip()
            collaborator_role = request.POST.get("collaborator_role", "collaborator")

            permission_level = ProjectMembership.LEVEL_OF_ROLE.get(collaborator_role)

            if permission_level is None:
                messages.error(request, _("This role does not exist."))
            elif collaborator_username:
                try:
                    collaborator = User.objects.get(username=collaborator_username)

                    # Check if already a collaborator
                    if ProjectMembership.objects.filter(
                        project=project, user=collaborator
                    ).exists():
                        messages.warning(
                            request,
                            _("%(username)s is already a collaborator")
                            % {"username": collaborator_username},
                        )
                    elif collaborator == project.owner:
                        messages.warning(
                            request,
                            _("Repository owner is already a collaborator"),
                        )
                    elif ProjectInvitation.objects.filter(
                        project=project, invited_user=collaborator, status="pending"
                    ).exists():
                        messages.warning(
                            request,
                            _("Invitation already sent to %(username)s")
                            % {"username": collaborator_username},
                        )
                    elif _collaborator_cap_message(project):
                        messages.error(request, _collaborator_cap_message(project))
                    else:
                        # An answered one would stand in the way of a new one.
                        ProjectInvitation.objects.filter(
                            project=project, invited_user=collaborator
                        ).delete()
                        try:
                            invitation = ProjectInvitation.objects.create(
                                project=project,
                                invited_user=collaborator,
                                invited_by=request.user,
                                role=collaborator_role,
                                permission_level=permission_level,
                            )
                            project_acts.record(
                                "member_invited",
                                project,
                                request.user,
                                request=request,
                                member=collaborator.username,
                                role=collaborator_role,
                            )

                            # Send email notification if user has email
                            if collaborator.email:
                                try:
                                    sent, detail = _send_invitation_mail(
                                        request, invitation
                                    )
                                    if not sent:
                                        raise RuntimeError(detail)
                                    logger.info(
                                        f"Sent invitation email to {collaborator.email}"
                                    )
                                    messages.success(
                                        request,
                                        _(
                                            "✓ Invitation sent to %(username)s! They'll receive an email at %(email)s"
                                        )
                                        % {
                                            "username": collaborator_username,
                                            "email": collaborator.email,
                                        },
                                    )
                                except Exception as e:
                                    logger.error(
                                        f"Failed to send invitation email to {collaborator.email}: {e}",
                                        exc_info=True,
                                    )
                                    messages.warning(
                                        request,
                                        _(
                                            "Invitation created for %(username)s, but email failed. They can check /invitations/"
                                        )
                                        % {"username": collaborator_username},
                                    )
                            else:
                                # No email - just notify
                                logger.warning(
                                    f"User {collaborator_username} has no email address"
                                )
                                messages.success(
                                    request,
                                    _(
                                        "✓ Invitation created for %(username)s (they have no email set - they can check /invitations/)"
                                    )
                                    % {"username": collaborator_username},
                                )
                        except Exception as e:
                            logger.error(
                                f"Failed to create invitation: {e}", exc_info=True
                            )
                            messages.error(
                                request,
                                told(e),
                            )

                except User.DoesNotExist:
                    messages.error(
                        request,
                        _('User "%(username)s" not found')
                        % {"username": collaborator_username},
                    )
            else:
                messages.error(request, _("Please enter a username"))

        elif action == "delete_repository":
            here = redirect("project_app:settings", username=username, slug=slug)
            typed = request.POST.get("confirmation", "")
            if not project_acts.names_project(project, typed):
                messages.error(
                    request,
                    _(
                        'Confirmation text does not match. Please type "%(text)s" exactly.'
                    )
                    % {"text": f"{username}/{project.name}"},
                )
                return here
            project_name = project.name
            try:
                project_acts.delete_project(project, request.user, request=request)
            except project_acts.ActRefused as refused:
                messages.error(request, refused.message)
                return here
            messages.success(
                request,
                _('Repository "%(name)s" has been deleted') % {"name": project_name},
            )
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
    in_project = {m.user_id: m for m in member_roles.members_of(project, request.user)}
    shown_as_guests = set()
    for invite in guest_invites:
        invite.shown_status = invite.display_status()
        # A guest who has access: the row of the member, for the role menu.
        invite.member = (
            in_project.get(invite.accepted_by_id)
            if invite.shown_status == invite.STATUS_ACCEPTED
            else None
        )
        if invite.member is not None:
            shown_as_guests.add(invite.accepted_by_id)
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
        "is_owner": project.owner_id == request.user.pk,
        "guest_invites": guest_invites,
        "guest_groups": guest_groups,
        "members": [m for m in in_project.values() if m.user_id not in shown_as_guests],
        "member_roles": member_roles.MEMBER_ROLES,
        "guest_roles": member_roles.GUEST_ROLES,
        # The raw invite link exists only here, once, right after creation.
        "guest_new_link": request.session.pop("guest_new_link", None),
        "guest_days_default": DEFAULT_ACCESS_DAYS,
        "guest_days_min": MIN_ACCESS_DAYS,
        "guest_days_max": MAX_ACCESS_DAYS,
        **_environment_context(project),
    }
    return render(request, "project_app/projects/settings.html", context)


# EOF
