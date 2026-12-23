"""
Workspace API Views - File content retrieval for the editor.
"""

import logging
from pathlib import Path

from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from apps.infra.project_app.services.failed_answer import (
    FILE_NOT_FOUND,
    FILE_NOT_READABLE,
    INCOMPLETE_REQUEST,
    NOT_A_FILE,
    NOT_A_TEXT_FILE,
    NO_PERMISSION,
    PROJECT_FOLDER_NOT_FOUND,
    PROJECT_NOT_FOUND,
)
from apps.infra.project_app.models import Project
from apps.infra.project_app.services.file_findings import (
    KEPT_MESSAGE,
    finding_in,
)
from apps.infra.project_app.services.filesystem.permissions import (
    canonical_repository_relative_path,
    is_hidden_repository_path,
    is_project_member,
    resolve_repository_path,
)
from apps.diagram_guard import withhold_active_diagrams
from apps.security import safe_log_field
from apps.user_content import user_file_response

logger = logging.getLogger(__name__)


@withhold_active_diagrams
@require_http_methods(["GET"])
def api_get_file_content(request, file_path):
    """Get file content for editing (supports both local and remote projects).

    Query parameters:
    - project_id: Required. The project ID.
    - raw: Optional. If 'true', returns raw file content (for images, PDFs, etc.)
    - download: Optional. If 'true', adds Content-Disposition header for download.
    """
    canonical_path = canonical_repository_relative_path(file_path)
    if canonical_path is None:
        return JsonResponse({"error": FILE_NOT_FOUND}, status=404)
    file_path = canonical_path.as_posix()
    project_id = request.GET.get("project_id")
    raw = request.GET.get("raw", "").lower() == "true"
    download = request.GET.get("download", "").lower() == "true"

    if not project_id:
        return JsonResponse({"error": INCOMPLETE_REQUEST}, status=400)

    try:
        project = Project.objects.select_related("owner").get(id=project_id)
    except Project.DoesNotExist:
        return JsonResponse({"error": PROJECT_NOT_FOUND}, status=404)

    # Check permissions
    member = is_project_member(request.user, project)
    if not (member or project.visibility == "public"):
        return JsonResponse({"error": NO_PERMISSION}, status=403)
    # Public visibility covers the project's published files only: hidden
    # paths (per-user tool config such as .mcp.json or .agents/) are for the
    # owner and collaborators. Answer 404 so existence is not disclosed.
    if not member and is_hidden_repository_path(canonical_path):
        return JsonResponse({"error": FILE_NOT_FOUND}, status=404)

    try:
        # TRIP projects: on-demand SSH file access
        if (
            project.project_type == "remote"
            and hasattr(project, "remote_config")
            and project.remote_config.connection_mode == "trip"
        ):
            from apps.infra.project_app.services.trip_backend import get_trip_backend

            backend = get_trip_backend(project)
            if not backend.exists(file_path):
                return JsonResponse({"error": FILE_NOT_FOUND}, status=404)
            if not backend.is_file(file_path):
                return JsonResponse({"error": NOT_A_FILE}, status=400)
            if raw:
                return user_file_response(
                    backend.read_file_bytes(file_path),
                    file_path.rsplit("/", 1)[-1],
                    download=download,
                )
            content = backend.read_file(file_path)
            return JsonResponse(
                {
                    "success": True,
                    "content": content,
                    "path": file_path,
                    "language": _detect_language(file_path, content),
                    "project_type": "trip",
                }
            )

        # Get project path (works for both local and remote projects)
        from apps.infra.project_app.services.project_service_manager import (
            ProjectServiceManager,
        )

        service_manager = ProjectServiceManager(project)
        project_path = service_manager.get_project_path()

        # The resolver returns None when the project's directory does not exist
        # on disk (a DB row whose working copy was never cloned, or was
        # removed). That is "nothing here", not a server fault: answer 404 so
        # the viewer shows a not-found state. `None / file_path` used to raise
        # TypeError and surface as a 500 (site audit 2026-09-14, D11).
        if project_path is None:
            return JsonResponse(
                {"success": False, "error": PROJECT_FOLDER_NOT_FOUND},
                status=404,
            )

        # Security check: canonical component-wise containment (a prefix match is NOT
        # containment -- project_path/"../proj-other" string-prefix-matches
        # project_path and would escape into another tenant's project).
        #
        # Authorization above intentionally permits public repository reads;
        # resolve_repository_path adds the separate VCS-metadata and symlink
        # boundary before any existence check or file read.
        file_full_path = resolve_repository_path(project_path, file_path)
        if file_full_path is None:
            return JsonResponse({"error": FILE_NOT_FOUND}, status=404)

        if not file_full_path.exists():
            return JsonResponse({"error": FILE_NOT_FOUND}, status=404)

        if not file_full_path.is_file():
            return JsonResponse({"error": NOT_A_FILE}, status=400)

        # A file the virus scan found something in is for the members only.
        finding = finding_in(project, file_full_path)
        if finding is not None and not member:
            return JsonResponse({"error": str(KEPT_MESSAGE)}, status=403)

        # Raw mode: return the file directly (for images, PDFs, etc.)
        if raw:
            return _serve_raw_file(file_full_path, file_path, download)

        # Text mode: return as JSON for Monaco editor
        # newline="": the editor gets, and saves, the file's own line ends.
        with open(file_full_path, "r", encoding="utf-8", newline="") as f:
            content = f.read()

        return JsonResponse(
            {
                "success": True,
                "content": content,
                "path": file_path,
                "language": _detect_language(file_path, content),
                "project_type": project.project_type,
                "finding": finding.name if finding else None,
            }
        )

    except UnicodeDecodeError:
        return JsonResponse({"error": NOT_A_TEXT_FILE}, status=400)
    except Exception:
        logger.exception("Error reading file %s", safe_log_field(file_path))
        return JsonResponse({"error": FILE_NOT_READABLE}, status=500)


def _serve_raw_file(file_path: Path, original_path: str, download: bool = False):
    """Serve a file as raw content (for images, PDFs, etc.)."""
    return user_file_response(open(file_path, "rb"), file_path.name, download=download)


def _detect_language(file_path, content=None):
    """Detect programming language from file extension, filename, or shebang."""
    basename = file_path.rsplit("/", 1)[-1].lower()
    filename_map = {
        "makefile": "shell",
        "dockerfile": "dockerfile",
        "bashrc": "shell",
        "bash_profile": "shell",
        "bash_aliases": "shell",
        "zshrc": "shell",
        "vimrc": "plaintext",
        "gitconfig": "ini",
    }
    if basename in filename_map:
        return filename_map[basename]
    ext = file_path.split(".")[-1].lower()
    language_map = {
        "py": "python",
        "js": "javascript",
        "ts": "typescript",
        "tsx": "typescript",
        "jsx": "javascript",
        "html": "html",
        "htm": "html",
        "css": "css",
        "scss": "scss",
        "less": "less",
        "json": "json",
        "md": "markdown",
        "yaml": "yaml",
        "yml": "yaml",
        "sh": "shell",
        "bash": "shell",
        "zsh": "shell",
        "r": "r",
        "tex": "latex",
        "bib": "bibtex",
        "xml": "xml",
        "svg": "xml",
        "sql": "sql",
        "go": "go",
        "rs": "rust",
        "java": "java",
        "c": "c",
        "cpp": "cpp",
        "h": "c",
        "hpp": "cpp",
        "rb": "ruby",
        "php": "php",
        "lua": "lua",
        "pl": "perl",
        "swift": "swift",
        "kt": "kotlin",
        "scala": "scala",
        "toml": "toml",
        "ini": "ini",
        "cfg": "ini",
        "conf": "ini",
    }
    lang = language_map.get(ext)
    if lang:
        return lang
    # Shebang detection for extensionless files
    if content:
        first_line = content.split("\n", 1)[0].lower()
        if first_line.startswith("#!"):
            if "python" in first_line:
                return "python"
            if "bash" in first_line or "/sh" in first_line:
                return "shell"
            if "node" in first_line:
                return "javascript"
            if "ruby" in first_line:
                return "ruby"
            if "perl" in first_line:
                return "perl"
            if "zsh" in first_line:
                return "shell"
    return "plaintext"


# EOF
