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
from django.utils.translation import gettext
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

from apps.infra.project_app.services.failed_answer import NOTEBOOK_NOT_FOUND, told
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


class NotebookConversionAPI(NotebookAPIView):
    """API for notebook format conversion."""

    def get(self, request, notebook_id, format_type):
        """Convert notebook to different formats."""
        try:
            manager = self.get_notebook_manager()
            notebook = manager.load_notebook(notebook_id)

            if not notebook:
                return JsonResponse(
                    {"status": "error", "message": NOTEBOOK_NOT_FOUND}, status=404
                )

            if format_type == "html":
                content = NotebookConverter.to_html(notebook)
                return JsonResponse(
                    {
                        "status": "success",
                        "format": "html",
                        "content": content,
                        "filename": f"{notebook.title}.html",
                    }
                )

            elif format_type == "python":
                content = NotebookConverter.to_python(notebook)
                return JsonResponse(
                    {
                        "status": "success",
                        "format": "python",
                        "content": content,
                        "filename": f"{notebook.title}.py",
                    }
                )

            elif format_type == "markdown":
                content = NotebookConverter.to_markdown(notebook)
                return JsonResponse(
                    {
                        "status": "success",
                        "format": "markdown",
                        "content": content,
                        "filename": f"{notebook.title}.md",
                    }
                )

            else:
                return JsonResponse(
                    {
                        "status": "error",
                        "message": gettext("Choose HTML, Python or Markdown."),
                    },
                    status=400,
                )

        except Exception as e:
            logger.error(
                f"Error converting notebook {notebook_id} to {format_type}: {e}"
            )
            return JsonResponse({"status": "error", "message": told(e)}, status=500)


# EOF
