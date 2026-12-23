#!/usr/bin/env python3
"""
API views for SciTeX-Code Jupyter notebook integration.
"""

import json
import logging
import threading

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.utils import timezone
from django.views import View
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

from apps.infra.project_app.services.failed_answer import told
from ...models import Notebook, CodeExecutionJob
from ...services.jupyter import (
    NotebookManager,
    NotebookExecutor,
    NotebookConverter,
    NotebookTemplates,
    NotebookValidator,
)

logger = logging.getLogger(__name__)


@method_decorator(login_required, name="dispatch")
class NotebookAPIView(View):
    """Base API view for notebook operations."""

    def get_notebook_manager(self):
        return NotebookManager(self.request.user)


class NotebookTemplatesAPI(NotebookAPIView):
    """API for notebook templates."""

    def get(self, request):
        """Get available notebook templates."""
        try:
            templates = [
                {
                    "id": "blank",
                    "name": "Blank Notebook",
                    "description": "Start with an empty notebook",
                    "category": "general",
                },
                {
                    "id": "data_analysis",
                    "name": "Data Analysis",
                    "description": "Structured template for data analysis projects",
                    "category": "analysis",
                },
                {
                    "id": "machine_learning",
                    "name": "Machine Learning",
                    "description": "Template for ML model development and evaluation",
                    "category": "ml",
                },
                {
                    "id": "visualization",
                    "name": "Data Visualization",
                    "description": "Create publication-ready visualizations",
                    "category": "visualization",
                },
            ]

            return JsonResponse({"status": "success", "templates": templates})

        except Exception as e:
            logger.error(f"Error getting templates: {e}")
            return JsonResponse({"status": "error", "message": told(e)}, status=500)
