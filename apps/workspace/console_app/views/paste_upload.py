"""Paste upload endpoint for terminal clipboard and drag-drop."""

from __future__ import annotations

import logging
from datetime import datetime

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from apps.infra.project_app.models import Project
from apps.infra.project_app.services import placing_files
from apps.infra.project_app.services.failed_answer import (
    INCOMPLETE_REQUEST,
    NO_FILE_CHOSEN,
    NO_PERMISSION,
    PROJECT_NOT_FOUND,
)
from apps.infra.spend_app.decorators import storage_write
from config.data_roots import owner_folder, users_data_root

logger = logging.getLogger(__name__)


@login_required
@require_POST
@storage_write
def api_paste_upload(request):
    """Upload pasted/dropped files to project's scitex/downloads/ directory.

    POST /console/api/paste-upload/
    Body: multipart form with 'files' field and 'project_id' field
    Returns: {"paths": ["scitex/downloads/20260305_014523_screenshot.png"]}
    """
    project_id = request.POST.get("project_id")
    if not project_id:
        return JsonResponse({"error": INCOMPLETE_REQUEST}, status=400)

    try:
        project = Project.objects.get(id=project_id)
    except Project.DoesNotExist:
        return JsonResponse({"error": PROJECT_NOT_FOUND}, status=404)

    # Check access
    if (
        project.owner != request.user
        and not project.collaborators.filter(id=request.user.id).exists()
    ):
        return JsonResponse({"error": NO_PERMISSION}, status=403)

    files = request.FILES.getlist("files")
    if not files:
        return JsonResponse({"error": NO_FILE_CHOSEN}, status=400)

    username = project.owner.username
    project_dir = owner_folder(users_data_root(), username) / "proj" / project.slug
    project_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    named = []
    for f in files:
        safe_name = f.name.replace("/", "_").replace("\\", "_").replace("..", "_")
        named.append((f"scitex/downloads/{timestamp}_{safe_name}", f.chunks()))
    try:
        # Two pastes within one second have the same name: both are kept.
        placed = placing_files.place(project_dir, named, placing_files.KEEP_BOTH)
    except placing_files.REFUSALS as stopped:
        return stopped.as_json()

    # Relative to the project root
    saved_paths = [one.path for one in placed]
    logger.info("Paste upload: %s", saved_paths)
    return JsonResponse({"paths": saved_paths})
