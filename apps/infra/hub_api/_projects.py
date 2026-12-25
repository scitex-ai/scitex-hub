"""``hub/projects``: research projects over /api/v1/hub/projects (rows #9-#14).

* ``GET    /api/v1/hub/projects``                 projects the caller can see
* ``GET    /api/v1/hub/projects/{project_id}``    one project
* ``POST   /api/v1/hub/projects``                 create (201 + Location)
* ``PATCH  /api/v1/hub/projects/{project_id}``    description / visibility / image version
* ``DELETE /api/v1/hub/projects/{project_id}``    delete (who manages it, with confirm)
* ``POST   /api/v1/hub/projects/validate``        is a name available? (read-only)

The public id is the handle ``owner/slug``, written ``owner~slug`` inside the
path segment (decision 2); every answer also carries the immutable ``uid``
(``prj_<hex>``), which survives a rename and is accepted as ``project_id``.
"Absent" and "not yours" are the same 404.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import Q
from scitex_sdk.app.api_exec import ApiPage, ApiProblem, unknown_project
from scitex_sdk.app.api_ops import ApiOperation
from scitex_sdk.app.api_plugin import ApiError, ApiField

from apps.infra.project_app.models import Project, ProjectMembership
from apps.infra.project_app.models.repository.project import (
    active_membership_q,
    member_of_q,
)
from apps.infra.project_app.services import project_acts
from apps.infra.project_app.services.project_from_template import (
    DEFAULT_TEMPLATE,
    TEMPLATES,
    CreationFailed,
    create_from_template,
)
from apps.infra.project_app.services.project_scope import (
    named_project,
    project_identifiers,
)

from . import _full_rights, _image_versions
from ._common import is_internal_host, rfc3339, user_of

_H = __name__
VISIBILITIES = ("public", "private")
#: Mirrors ``apps.workspace.apps_app.models.CATEGORY_CHOICES`` (a test checks).
APP_CATEGORIES = (
    "writing",
    "visualization",
    "data",
    "analysis",
    "reference",
    "utility",
    "social",
    "other",
)

OPERATIONS = (
    ApiOperation(
        "hub",
        "projects",
        "list",
        f"{_H}:list_projects",
        summary="Projects the caller owns or collaborates on",
        params=(ApiField("q", "string", False, "Name fragment"),),
        paginated=True,
        default_limit=50,
        max_limit=200,
    ),
    ApiOperation(
        "hub",
        "projects",
        "get",
        f"{_H}:get_project",
        summary="One project by owner~slug or uid",
    ),
    ApiOperation(
        "hub",
        "projects",
        "create",
        f"{_H}:create_project",
        summary="Create a project owned by the caller",
        params=(
            ApiField("name", "string", True, "Project name"),
            ApiField("description", "string", False),
            ApiField(
                "visibility",
                "string",
                False,
                "Default private. public: on the site, or a key with full rights",
                VISIBILITIES,
            ),
            ApiField(
                "template",
                "string",
                False,
                "The files it starts with. minimal (default): the same as the page "
                "/new/, with folders for data, scripts, figures and results; research: "
                "the full research template; blank: no template, for a program that "
                "brings its own files",
                TEMPLATES,
            ),
            ApiField(
                "samples",
                "boolean",
                False,
                "Example data, script and figure in a minimal project (default true). "
                "false when the user brings own sources: data/ then holds only theirs",
            ),
            ApiField("is_app", "boolean", False, "Mark it as an app project"),
            ApiField(
                "app_category",
                "string",
                False,
                "App sub-category (with is_app)",
                APP_CATEGORIES,
            ),
        ),
        errors=(
            ApiError("hub.invalid_name", 400, "The name is not a valid project name"),
            ApiError("hub.project_exists", 409, "The caller already has this name"),
            ApiError(
                "hub.app_category_needs_app", 400, "app_category needs is_app=true"
            ),
            ApiError(
                "hub.creation_failed", 503, "A step failed; nothing was kept, try again"
            ),
            _full_rights.ERROR,
        ),
    ),
    ApiOperation(
        "hub",
        "projects",
        "update",
        f"{_H}:update_project",
        summary="Change a project's description, visibility or image version",
        params=(
            ApiField("description", "string", False),
            ApiField(
                "visibility",
                "string",
                False,
                "Who manages the project, on the site or with a key with full rights",
                VISIBILITIES,
            ),
            _image_versions.FIELD,
        ),
        errors=(
            ApiError("hub.owner_only", 403, "Only who manages the project may do this"),
            _full_rights.ERROR,
            *_image_versions.ERRORS,
        ),
    ),
    ApiOperation(
        "hub",
        "projects",
        "delete",
        f"{_H}:delete_project",
        summary="Delete a project and its files (owner; confirm by naming it)",
        params=(
            ApiField(
                "confirm",
                "string",
                True,
                "The project's id (owner~slug), uid or handle (owner/slug), typed out",
            ),
        ),
        errors=(
            ApiError("hub.owner_only", 403, "Only who manages the project may do this"),
            ApiError(
                "hub.confirmation_mismatch", 400, "confirm does not name this project"
            ),
            ApiError("hub.project_protected", 422, "This project cannot be deleted"),
        ),
    ),
    ApiOperation(
        "hub",
        "projects",
        "validate",
        f"{_H}:validate_project",
        item=False,
        read_only=True,
        summary="Whether the caller could create a project with this name",
        params=(ApiField("name", "string", True),),
    ),
)


def handle(project) -> str:
    return f"{project.owner.username}/{project.slug}"


def role(project, user) -> str:
    if project.owner_id == getattr(user, "pk", None):
        return "owner"
    membership = ProjectMembership.objects.filter(
        active_membership_q(), project=project, user=user
    ).first()
    if membership is not None:
        return str(membership.permission_level)
    return "viewer"


def clone_urls(project) -> dict:
    """The Git remotes shown on the project page (the same settings).

    A remote on an internal host (the dev/staging defaults ``127.0.0.1``,
    ``localhost``, ``gitea``) is null: an outside caller cannot reach it, and
    an address that only works inside the Hub's network is not a clone URL.
    """
    if getattr(project, "project_type", "local") == "remote":
        return {"https": None, "ssh": None}
    base = getattr(settings, "SCITEX_HUB_GITEA_URL", "")
    domain = getattr(settings, "SCITEX_HUB_GIT_DOMAIN", "")
    port = getattr(settings, "SCITEX_HUB_GITEA_SSH_PORT", "")
    path = f"{project.owner.username}/{project.slug}.git"
    https_ok = bool(base) and not is_internal_host(urlsplit(base).hostname)
    ssh_ok = bool(domain and port) and not is_internal_host(domain)
    return {
        "https": f"{base.rstrip('/')}/{path}" if https_ok else None,
        "ssh": f"ssh://git@{domain}:{port}/{path}" if ssh_ok else None,
    }


def serialize(project, user) -> dict:
    return {
        "id": handle(project).replace("/", "~"),
        "handle": handle(project),
        "uid": f"prj_{project.uid.hex}",
        "name": project.name,
        "description": project.description or "",
        "visibility": project.visibility,
        "is_app": bool(project.is_app),
        "owner": project.owner.username,
        "role": role(project, user),
        "created_at": rfc3339(project.created_at),
        "updated_at": rfc3339(project.updated_at),
        "web_url": f"/{handle(project)}/",
        # The project opened in an app: put the app's name for {app}.
        "app_url_template": f"/apps/{{app}}/?project={handle(project)}",
        "clone_urls": clone_urls(project),
    }


def find(project_id: str, user, parameter: str = "project_id") -> Project:
    """The project any identifier names, if ``user`` may see it; else 404.

    The id, uid and handle are parsed by the one project-identifier parser
    (``project_scope.named_project``) that every project-taking operation
    uses. Absent and not-visible are the same ``api.unknown_project``.
    """
    project = named_project(
        Project.objects.select_related("owner"), user, project_id
    )
    if project is None or not project.can_view(user):
        raise unknown_project(project_id, parameter)
    return project


def availability(name: str, owner) -> tuple[str | None, str]:
    """``(reason, message)`` for a candidate name; ``reason`` None = available.

    The same name rule and uniqueness checks as the project-creation page.
    """
    valid, error = Project.validate_repository_name(name)
    if not valid:
        return "invalid", error
    if Project.objects.filter(owner=owner, name=name).exists():
        return "exists", f'you already have a project named "{name}"'
    from django.utils.text import slugify

    try:
        from apps.infra.gitea_app.api_client import GiteaClient

        if GiteaClient().get_repository(owner=owner.username, repo=slugify(name)):
            return "repository_exists", f'a repository "{slugify(name)}" already exists'
    except Exception:  # noqa: BLE001 - Gitea down: the page also creates
        pass
    return None, f'"{name}" is available'


def list_projects(call) -> ApiPage:
    user = user_of(call)
    rows = (
        Project.objects.select_related("owner")
        .filter(Q(owner=user) | member_of_q(user))
        .distinct()
        .order_by("-updated_at", "pk")
    )
    if call.params.get("q"):
        rows = rows.filter(name__icontains=call.params["q"])
    total = rows.count()
    page = list(rows[call.offset : call.offset + call.limit])
    return ApiPage(
        [serialize(p, user) for p in page],
        has_more=call.offset + len(page) < total,
        total=total,
    )


def get_project(call) -> dict:
    return serialize(find(call.id, user_of(call)), user_of(call))


def _creation_gate(user) -> None:
    """The web page's checks for a new project (``gate.require_new_project``),
    as the SDK's storage problem (``host.<code>`` with ``link``)."""
    from scitex_sdk.host import StorageRefused

    from apps.infra.spend_app.services import gate

    try:
        gate.require_new_project(user)
    except gate.Refused as exc:
        raise StorageRefused(
            exc.message, exc.http_status, code=exc.code, link=exc.link or None
        ) from None


def create_project(call) -> dict:
    user = user_of(call)
    name = call.params["name"]
    _full_rights.visibility_gate(call, "private")
    reason, message = availability(name, user)
    if reason == "invalid":
        raise ApiProblem(400, "hub.invalid_name", message)
    if reason is not None:
        raise ApiProblem(409, "hub.project_exists", message)
    is_app = bool(call.params.get("is_app", False))
    app_category = call.params.get("app_category") or ""
    if app_category and not is_app:
        raise ApiProblem(
            400, "hub.app_category_needs_app", "app_category is only valid with is_app"
        )
    template = call.params.get("template") or DEFAULT_TEMPLATE
    _creation_gate(user)
    chosen = {
        "name": name,
        "slug": Project.generate_unique_slug(name, owner=user),
        "description": call.params.get("description", "").strip(),
        "visibility": call.params.get("visibility", "private"),
    }
    if is_app or template == "blank":
        # An app project gets its files from the app maker.
        project = Project.objects.create(
            owner=user, is_app=is_app, app_category=app_category, **chosen
        )
    else:
        try:
            project = create_from_template(
                user,
                template=template,
                with_samples=bool(call.params.get("samples", True)),
                **chosen,
            )
        except CreationFailed as failed:
            raise ApiProblem(503, "hub.creation_failed", str(failed)) from None
    return serialize(project, user)


def _refused(refused) -> ApiProblem:
    return ApiProblem(refused.status, f"hub.{refused.code}", refused.message)


def update_project(call) -> dict:
    user = user_of(call)
    project = find(call.id, user)
    if not project.can_edit(user):
        # A public project is visible, so refusing it is a 403; a private
        # one the caller cannot edit was already a 404 in ``find``.
        raise ApiProblem(403, "api.forbidden", "you cannot edit this project")
    fields = []
    if "visibility" in call.params:
        if not project.can_manage(user):
            raise ApiProblem(
                403, "hub.owner_only", "only who manages the project may do this"
            )
        _full_rights.visibility_gate(call, project.visibility)
    if "description" in call.params:
        project.description = call.params["description"].strip()
        fields.append("description")
    chosen = {}
    if "image_version" in call.params:  # may be refused: before anything is saved
        version = _image_versions.switch(project, call.params["image_version"])
        chosen = {"image_version": version}
    try:
        if "visibility" in call.params:
            project_acts.change_visibility(
                project, call.params["visibility"], user, request=call.request
            )
        if fields:
            project.save(update_fields=[*fields, "updated_at"])
    except project_acts.ActRefused as refused:
        raise _refused(refused) from None
    except ValidationError as refused:
        code = getattr(refused, "code", None) or "invalid"
        raise ApiProblem(409, f"hub.{code}", " ".join(refused.messages)) from None
    return {**serialize(project, user), **chosen}


def delete_project(call) -> None:
    user = user_of(call)
    project = find(call.id, user)
    if not project.can_manage(user):
        raise ApiProblem(
            403, "hub.owner_only", "only who manages the project may delete it"
        )
    names = project_identifiers(project)
    if call.params["confirm"].strip() not in names:
        raise ApiProblem(
            400,
            "hub.confirmation_mismatch",
            "confirm must name this project: " + ", ".join(map(repr, names)),
        )
    if project.is_home:
        raise ApiProblem(
            422, "hub.project_protected", "the home project cannot be deleted"
        )
    try:
        project_acts.delete_project(project, user, request=call.request)
    except project_acts.ActRefused as refused:
        raise _refused(refused) from None
    return None


def validate_project(call) -> dict:
    from django.utils.text import slugify

    name = call.params["name"]
    reason, message = availability(name, user_of(call))
    return {
        "name": name,
        "available": reason is None,
        "reason": reason,
        "message": message,
        "slug": slugify(name) or None,
    }
