"""
Execution environment management views.
"""

import logging
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods
from django.utils.translation import gettext
import json
from apps.infra.project_app.services.failed_answer import told

logger = logging.getLogger(__name__)


@login_required
def environments(request):
    """List user's execution environments."""
    from ..services.environment_manager import EnvironmentManager

    env_manager = EnvironmentManager(request.user)
    environments = env_manager.list_environments()

    context = {"environments": environments, "total_environments": len(environments)}
    return render(request, "console_app/environments.html", context)


@login_required
@require_http_methods(["POST"])
def create_environment(request):
    """Create a new execution environment."""
    try:
        from ..services.environment_manager import EnvironmentManager

        data = json.loads(request.body)
        name = data.get("name", "").strip()
        requirements = data.get("requirements", [])

        if not name:
            return JsonResponse({"error": gettext("Enter a name first.")}, status=400)

        env_manager = EnvironmentManager(request.user)
        environment = env_manager.create_environment(name, requirements)

        return JsonResponse(
            {
                "success": True,
                "environment": {
                    "id": environment.env_id,
                    "name": environment.name,
                    "requirements": [str(req) for req in environment.requirements],
                    "created_at": environment.created_at.isoformat(),
                },
            }
        )

    except Exception as e:
        logger.exception("create_environment failed")
        return JsonResponse({"error": told(e)}, status=500)


@login_required
def environment_detail(request, env_id):
    """View environment details."""
    from ..services.environment_manager import EnvironmentManager

    env_manager = EnvironmentManager(request.user)
    env_info = env_manager.get_environment_info(env_id)

    if not env_info:
        messages.error(request, _("Environment not found."))
        return redirect("console:environments")

    context = {"environment": env_info}
    return render(request, "console_app/environment_detail.html", context)
