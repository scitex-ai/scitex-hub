#!/usr/bin/env python3
"""
API views for Project Service lifecycle management (start/stop).
"""

import json
import logging

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.utils.translation import gettext
from django.views import View

from apps.infra.project_app.models.repository.project import Project
from apps.infra.project_app.services.failed_answer import (
    INCOMPLETE_REQUEST,
    did_not_work,
    told,
)
from apps.infra.spend_app.services.gate import Refused, refusal_json
from apps.workspace.console_app.services.project_service_manager import (
    ProjectServiceManager,
)

logger = logging.getLogger(__name__)


@method_decorator(login_required, name="dispatch")
class ProjectServiceAPIView(View):
    """Base API view for project service operations."""

    def get_service_manager(self):
        return ProjectServiceManager()


class ServiceStartAPI(ProjectServiceAPIView):
    """API for starting services."""

    def post(self, request, username, project_slug):
        """
        Start a service for a project.

        Request body:
            {
                "service_type": "jupyter",
                "config": {}  # Optional service configuration
            }

        Returns:
            {
                "success": true,
                "service_id": "uuid",
                "service_type": "jupyter",
                "port": 18800,
                "url": "/username/project/jupyter/",
                "status": "starting"  # "running" only once SLURM + probe agree
            }
        """
        try:
            # Get project
            project = get_object_or_404(
                Project, owner__username=username, slug=project_slug
            )

            # Parse request
            data = json.loads(request.body)
            service_type = data.get("service_type")
            config = data.get("config", {})

            if not service_type:
                return JsonResponse(
                    {"success": False, "error": INCOMPLETE_REQUEST}, status=400
                )

            # Start service
            manager = self.get_service_manager()
            service = manager.start_service(
                user=request.user,
                project=project,
                service_type=service_type,
                config=config,
            )

            # The hub proxy is the only way in; no port is exposed.
            service_url = f"/{username}/{project_slug}/{service.service_type}/"

            return JsonResponse(
                {
                    "success": True,
                    "service_id": str(service.service_id),
                    "service_type": service.service_type,
                    "port": service.port,
                    "url": service_url,
                    "status": service.status,
                }
            )

        except Refused as e:
            return refusal_json(e)
        except PermissionDenied as e:
            return JsonResponse({"success": False, "error": str(e)}, status=403)
        except ValidationError as e:
            return JsonResponse({"success": False, "error": told(e)}, status=400)
        except Exception as e:
            logger.error(f"Failed to start service: {e}", exc_info=True)
            return JsonResponse({"success": False, "error": did_not_work()}, status=500)


class ServiceStopAPI(ProjectServiceAPIView):
    """API for stopping services."""

    def post(self, request, service_id):
        """
        Stop a running service.

        Returns:
            {
                "success": true,
                "message": "Service stopped"
            }
        """
        try:
            manager = self.get_service_manager()
            stopped = manager.stop_service(user=request.user, service_id=service_id)

            if stopped:
                return JsonResponse({"success": True, "message": "Service stopped"})
            else:
                return JsonResponse(
                    {"success": False, "error": gettext("This service was not found.")},
                    status=404,
                )

        except PermissionDenied as e:
            return JsonResponse({"success": False, "error": str(e)}, status=403)
        except Exception as e:
            logger.error(f"Failed to stop service: {e}", exc_info=True)
            return JsonResponse({"success": False, "error": did_not_work()}, status=500)
