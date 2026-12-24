"""POST /<username>/<slug>/settings/members/role/ and .../members/remove/.

Another role for a member, or the end of the membership. ``member`` is the
membership's id and ``role`` one of the member roles. ``next`` in the answer says
where to go when the page no longer holds: somebody stepped down, left or was
removed. The rules are ``services.member_roles``.
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.infra.project_app.services import member_roles
from apps.infra.project_app.utils.project_lookup import get_project_by_owner_slug


@login_required
@require_POST
def member_role(request, username, slug):
    project = get_project_by_owner_slug(username, slug)
    try:
        membership = member_roles.change_role(
            project,
            request.POST.get("member", ""),
            request.POST.get("role", ""),
            request.user,
            request=request,
        )
    except member_roles.RoleRefused as refused:
        return JsonResponse(
            {"success": False, "message": refused.message}, status=refused.status
        )
    answer = {
        "success": True,
        "role": membership.role,
        "message": member_roles.saved_words(membership),
    }
    if not project.can_manage(request.user):
        answer["next"] = project.get_absolute_url()
    return JsonResponse(answer)


@login_required
@require_POST
def member_remove(request, username, slug):
    project = get_project_by_owner_slug(username, slug)
    try:
        user = member_roles.remove_member(
            project, request.POST.get("member", ""), request.user, request=request
        )
    except member_roles.RoleRefused as refused:
        return JsonResponse(
            {"success": False, "message": refused.message}, status=refused.status
        )
    there = "/"
    if user != request.user:
        there = reverse("project_app:settings", args=[username, slug])
    elif project.is_public():
        there = project.get_absolute_url()
    return JsonResponse(
        {"success": True, "message": _("Access removed."), "next": there}
    )


# EOF
