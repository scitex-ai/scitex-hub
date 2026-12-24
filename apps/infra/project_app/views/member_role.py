"""POST /<username>/<slug>/settings/members/role/: another role for a member.

``member`` is the membership's id and ``role`` one of the member roles. The
answer names the role that holds now, also after a refusal, so the page can show
it. The rules are ``services.member_roles``.
"""

from __future__ import annotations

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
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
    return JsonResponse(
        {
            "success": True,
            "role": membership.role,
            "message": member_roles.saved_words(membership),
        }
    )


# EOF
