#!/usr/bin/env python3
"""
API views for Project Service listing and metadata.
"""

import logging
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.infra.project_app.services.failed_answer import (
    PROJECT_NOT_FOUND,
    did_not_work,
)
from apps.infra.project_app.models.repository.project import Project
from apps.workspace.console_app.models import ProjectService
from apps.workspace.console_app.services.project_service_manager import (
    ProjectServiceManager,
)

logger = logging.getLogger(__name__)


@method_decorator(login_required, name="dispatch")
class ProjectServiceAPIView(View):
    """Base API view for project service operations."""

    def get_service_manager(self):
        return ProjectServiceManager()


class ServiceListAPI(ProjectServiceAPIView):
    """API for listing services."""

    def get(self, request, username, project_slug):
        """
        List active services for a project.

        Returns:
            {
                "success": true,
                "services": [
                    {
                        "service_id": "uuid",
                        "service_type": "tensorboard",
                        "port": 10100,
                        "url": "/username/project/jupyter/",
                        "status": "running",
                        "started_at": "2025-11-26T00:00:00Z",
                        "uptime": 3600
                    }
                ]
            }
        """
        try:
            # Get project
            project = Project.objects.filter(
                owner__username=username, slug=project_slug
            ).first()

            # Not there, or not theirs: the same answer.
            manager = self.get_service_manager()
            if project is None or not manager._has_project_access(
                request.user, project
            ):
                return JsonResponse(
                    {"success": False, "error": PROJECT_NOT_FOUND}, status=404
                )

            # Get active services
            services = ProjectService.objects.filter(
                project=project, status__in=["starting", "running"]
            )

            service_data = []
            for service in services:
                # Honest status: SLURM state + health probe, not a stored flag.
                if manager.refresh_status(service) not in ("starting", "running"):
                    continue
                service_data.append(
                    {
                        "service_id": str(service.service_id),
                        "service_type": service.service_type,
                        "port": service.port,
                        "url": f"/{username}/{project_slug}/{service.service_type}/",
                        "status": service.status,
                        "started_at": service.started_at.isoformat(),
                        "uptime": service.uptime,
                    }
                )

            return JsonResponse({"success": True, "services": service_data})

        except Exception as e:
            logger.error(f"Failed to list services: {e}", exc_info=True)
            return JsonResponse({"success": False, "error": did_not_work()}, status=500)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def service_types_api(request):
    """
    Get available service types.

    Returns:
        {
            "success": true,
            "service_types": [
                {
                    "id": "tensorboard",
                    "name": "TensorBoard",
                    "description": "TensorFlow visualization tool"
                },
                ...
            ]
        }
    """
    # Only types with a working launcher (see project_service_manager).
    service_types = [
        {
            "id": "jupyter",
            "name": "Jupyter Lab",
            "description": "Interactive Python notebook environment (SLURM job)",
        },
    ]

    return Response({"success": True, "service_types": service_types})
