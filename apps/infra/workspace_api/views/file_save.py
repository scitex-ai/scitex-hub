"""Workspace API - Save file content (shared across all modules)."""

import json
import logging

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from apps.infra.project_app.models import Project
from apps.infra.project_app.services import guest_writing
from apps.infra.project_app.services import keys_in_changes
from apps.infra.project_app.services.editable_text import (
    ChangedMeanwhile,
    NotEditable,
    save_edited,
)
from apps.infra.project_app.services.failed_answer import (
    INCOMPLETE_REQUEST,
    NO_PERMISSION,
    NOT_A_TEXT_FILE,
    PATH_NOT_ALLOWED,
    PROJECT_NOT_FOUND,
    failed_json,
)
from apps.infra.project_app.services.filesystem.permissions import (
    in_vcs_metadata,
    validate_path_in_project,
)
from apps.infra.spend_app.decorators import storage_write

logger = logging.getLogger(__name__)


@login_required
@require_http_methods(["POST"])
@storage_write
def api_save_file(request):
    """Save file content (supports both local and remote projects).

    ``opened`` (optional) is the text the person started from. When the file
    has changed since, nothing is saved and the answer is 409.
    """
    try:
        data = json.loads(request.body)
        project_id = data.get("project_id")
        file_path = data.get("path")
        content = data.get("content")
        opened = data.get("opened")

        if not project_id or not file_path or content is None:
            return JsonResponse({"error": INCOMPLETE_REQUEST}, status=400)

        project = Project.objects.for_user(request.user).filter(id=project_id).first()
        if project is None:  # not there, or not for this person: one answer
            return JsonResponse({"error": PROJECT_NOT_FOUND}, status=404)

        if not project.can_edit(request.user):
            return JsonResponse({"error": NO_PERMISSION}, status=403)

        from apps.infra.project_app.services.project_service_manager import (
            ProjectServiceManager,
        )

        service_manager = ProjectServiceManager(project)
        project_path = service_manager.get_project_path()

        if guest_writing.refuses(request.user, project_path, file_path):
            return JsonResponse({"error": guest_writing.REFUSED}, status=403)

        file_full_path = project_path / file_path

        # Security check: component-wise containment. A prefix match is NOT
        # containment -- ".." escapes into a sibling project on disk that
        # merely shares a string prefix. Ownership is already enforced above
        # via project.can_edit(request.user); this confines the write to the
        # project the caller is authorized for.
        if not validate_path_in_project(
            project_path, file_full_path
        ) or in_vcs_metadata(project_path, file_path):
            return JsonResponse({"error": PATH_NOT_ALLOWED}, status=400)

        if file_full_path.is_file():
            save_edited(file_full_path, content, opened)
        else:
            keys_in_changes.check_save(file_full_path, content)
            file_full_path.parent.mkdir(parents=True, exist_ok=True)
            file_full_path.write_text(content, encoding="utf-8")

        return JsonResponse(
            {
                "success": True,
                "message": "File saved successfully",
                "path": file_path,
                "project_type": project.project_type,
            }
        )

    except keys_in_changes.KeysInChange as stopped:
        return stopped.as_json()
    except NotEditable:
        return JsonResponse({"error": NOT_A_TEXT_FILE}, status=400)
    except ChangedMeanwhile:
        return JsonResponse(
            {
                "code": "changed_meanwhile",
                "error": _(
                    "This file was changed after you opened it, so it was not "
                    "saved. Copy your text, open the file again and put your "
                    "changes in."
                ),
            },
            status=409,
        )
    except Exception as e:
        logger.error(f"Error saving file: {e}", exc_info=True)
        return failed_json()


# EOF
