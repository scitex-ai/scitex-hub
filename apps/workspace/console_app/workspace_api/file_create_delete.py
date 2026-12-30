"""
Code Workspace API Views - File operations for the simple editor.
"""

import json
import logging

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from apps.infra.project_app.models import Project
from apps.infra.project_app.services import keys_in_changes
from apps.infra.project_app.services.failed_answer import (
    INCOMPLETE_REQUEST,
    NO_PERMISSION,
    NOT_FOUND,
    PATH_NOT_ALLOWED,
    PROJECT_NOT_FOUND,
    failed_json,
)
from apps.infra.project_app.services.filesystem.permissions import (
    in_vcs_metadata,
    names_vcs_metadata,
    validate_path_in_project,
)
from apps.infra.spend_app.decorators import storage_write

logger = logging.getLogger(__name__)


@login_required
@require_http_methods(["POST"])
@storage_write
def api_create_file(request):
    """Create a new file (supports both local and remote projects)."""
    try:
        data = json.loads(request.body)
        project_id = data.get("project_id")
        file_path = data.get("path")
        content = data.get("content", "")

        if not project_id or not file_path:
            return JsonResponse({"error": INCOMPLETE_REQUEST}, status=400)

        # Also for a project on another host, whose links we cannot follow here.
        if names_vcs_metadata(file_path):
            return JsonResponse({"error": PATH_NOT_ALLOWED}, status=400)

        project = Project.objects.for_user(request.user).filter(id=project_id).first()
        if project is None:  # not there, or not for this person: one answer
            return JsonResponse({"error": PROJECT_NOT_FOUND}, status=404)

        # Write access: owner or collaborator with write/admin permission_level
        if not project.can_edit(request.user):
            return JsonResponse({"error": NO_PERMISSION}, status=403)

        # TRIP projects: on-demand SSH file access
        if (
            project.project_type == "remote"
            and hasattr(project, "remote_config")
            and project.remote_config.connection_mode == "trip"
        ):
            from apps.infra.project_app.services.trip_backend import get_trip_backend

            backend = get_trip_backend(project)
            if backend.exists(file_path):
                return JsonResponse(
                    {"error": "File already exists", "code": "exists"}, status=400
                )
            backend.write_file(file_path, content)
            return JsonResponse(
                {
                    "success": True,
                    "message": "File created successfully",
                    "path": file_path,
                    "project_type": "trip",
                }
            )

        # Get project path (works for both local and remote projects)
        from apps.infra.project_app.services.project_service_manager import (
            ProjectServiceManager,
        )

        service_manager = ProjectServiceManager(project)
        project_path = service_manager.get_project_path()

        file_full_path = project_path / file_path

        # Security check: component-wise containment, not a string prefix.
        if not validate_path_in_project(
            project_path, file_full_path
        ) or in_vcs_metadata(project_path, file_path):
            return JsonResponse({"error": PATH_NOT_ALLOWED}, status=400)

        # Check if file already exists
        if file_full_path.exists():
            return JsonResponse(
                {"error": "File already exists", "code": "exists"}, status=400
            )

        # Create parent directories if needed
        keys_in_changes.check_save(file_full_path, content)
        file_full_path.parent.mkdir(parents=True, exist_ok=True)

        # Create file
        with open(file_full_path, "x", encoding="utf-8") as f:
            f.write(content)

        # Auto-commit disabled - users should commit manually when ready
        # New files will show as "untracked" in git gutter

        return JsonResponse(
            {
                "success": True,
                "message": "File created successfully",
                "path": file_path,
                "project_type": project.project_type,
            }
        )

    except keys_in_changes.KeysInChange as stopped:
        return stopped.as_json()
    except FileExistsError:
        return JsonResponse(
            {"error": "File already exists", "code": "exists"}, status=400
        )
    except Exception as e:
        logger.error(f"Error creating file: {e}", exc_info=True)
        return failed_json()


@login_required
@require_http_methods(["POST"])
def api_delete_file(request):
    """Delete a file or folder (supports both local and remote projects)."""
    try:
        data = json.loads(request.body)
        project_id = data.get("project_id")
        file_path = data.get("path")

        if not project_id or not file_path:
            return JsonResponse({"error": INCOMPLETE_REQUEST}, status=400)

        if names_vcs_metadata(file_path):
            return JsonResponse({"error": PATH_NOT_ALLOWED}, status=400)

        project = Project.objects.for_user(request.user).filter(id=project_id).first()
        if project is None:  # not there, or not for this person: one answer
            return JsonResponse({"error": PROJECT_NOT_FOUND}, status=404)

        # Write access: owner or collaborator with write/admin permission_level
        if not project.can_edit(request.user):
            return JsonResponse({"error": NO_PERMISSION}, status=403)

        # TRIP projects: on-demand SSH file access
        if (
            project.project_type == "remote"
            and hasattr(project, "remote_config")
            and project.remote_config.connection_mode == "trip"
        ):
            from apps.infra.project_app.services.trip_backend import get_trip_backend

            backend = get_trip_backend(project)
            if not backend.exists(file_path):
                return JsonResponse({"error": NOT_FOUND}, status=404)
            backend.delete(file_path)
            return JsonResponse(
                {
                    "success": True,
                    "message": "Deleted successfully",
                    "path": file_path,
                    "project_type": "trip",
                }
            )

        # Get project path (works for both local and remote projects)
        from apps.infra.project_app.services.project_service_manager import (
            ProjectServiceManager,
        )

        service_manager = ProjectServiceManager(project)
        project_path = service_manager.get_project_path()

        file_full_path = project_path / file_path

        # Security check: component-wise containment, not a string prefix.
        # Sinks below are shutil.rmtree / Path.unlink -- a prefix match would
        # let an authorized-for-project-A caller DELETE another tenant's tree.
        if not validate_path_in_project(
            project_path, file_full_path
        ) or in_vcs_metadata(project_path, file_path):
            return JsonResponse({"error": PATH_NOT_ALLOWED}, status=400)

        if not file_full_path.exists():
            return JsonResponse({"error": NOT_FOUND}, status=404)

        # Delete file or folder
        import shutil

        if file_full_path.is_dir():
            shutil.rmtree(file_full_path)
        else:
            file_full_path.unlink()

        # Auto-commit disabled - users should commit manually when ready
        # Deleted files will show with strike-through in git gutter until committed

        return JsonResponse(
            {
                "success": True,
                "message": "Deleted successfully",
                "path": file_path,
                "project_type": project.project_type,
            }
        )

    except Exception as e:
        logger.error(f"Error deleting: {e}", exc_info=True)
        return failed_json()


# EOF
