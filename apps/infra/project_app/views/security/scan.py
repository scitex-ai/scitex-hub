"""
Security scan views for SciTeX projects
"""

from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponseForbidden, JsonResponse
from django.views.decorators.http import require_http_methods
from django.core.paginator import Paginator
import logging

from apps.infra.project_app.models import Project

# TODO: Fix when security models are properly structured
# from apps.infra.project_app.models.security import SecurityScanResult
from apps.infra.project_app.services.security_scanning import SecurityScanner

logger = logging.getLogger(__name__)


@login_required
def security_scan_history(request, username, slug):
    """
    View scan history
    """
    project = get_object_or_404(Project, slug=slug, owner__username=username)

    # Check permissions
    if not project.can_view(request.user):
        return HttpResponseForbidden("You don't have permission to view this project")

    # Get scan history
    scans = SecurityScanResult.objects.filter(project=project).order_by("-started_at")

    # Pagination
    paginator = Paginator(scans, 25)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    context = {
        "project": project,
        "page_obj": page_obj,
    }

    return render(request, "project_app/security/scan_history.html", context)


@login_required
@require_http_methods(["POST"])
def trigger_security_scan(request, username, slug):
    """
    Trigger a security scan for the project
    """
    project = get_object_or_404(Project, slug=slug, owner__username=username)

    # Check permissions
    if not project.can_edit(request.user):
        return JsonResponse({"error": "Permission denied"}, status=403)

    try:
        # Create scanner and run scan
        scanner = SecurityScanner(project)
        results = scanner.run_full_scan(user=request.user)

        serious = results["critical"] + results["high"]
        messages.success(
            request,
            ngettext(
                "Security scan completed. Found %(count)d critical/high severity issue.",
                "Security scan completed. Found %(count)d critical/high severity issues.",
                serious,
            )
            % {"count": serious},
        )

        return JsonResponse(
            {
                "success": True,
                "scan_id": results.get("scan_id"),
                "alerts": {
                    "critical": results["critical"],
                    "high": results["high"],
                    "medium": results["medium"],
                    "low": results["low"],
                },
                "duration": results.get("duration", 0),
            }
        )

    except Exception as e:
        logger.error(f"Security scan failed: {e}")
        return JsonResponse({"error": str(e)}, status=500)
