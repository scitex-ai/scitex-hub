"""Hub provider for the SciTeX SDK project picker (project-scope apps).

Implements the SDK ``ProjectProvider`` contract (``scitex_sdk.ui.project_scope``):

- the listing is only projects the user can access: owned plus shared through
  ``ProjectMembership``; other users' projects never appear, public or not;
- the last visited project is ``UserProfile.last_active_repository``;
- an explicit project (``?project=owner/slug``) always wins; an inaccessible
  one resolves to ``None`` instead of silently opening the stored one. It
  becomes the last visited one when a person opens the page, and that is
  decided once for the whole site, in ``middleware_opened_project``.
"""

from __future__ import annotations

import json
import uuid
from typing import Optional

from django.db.models import Q
from scitex_sdk.ui.project_scope import ProjectEntry

from apps.infra.project_app.models import Project
from apps.infra.project_app.models.repository.project import member_of_q
from apps.infra.project_app.services.filesystem.paths import get_project_root_path
from apps.infra.project_app.utils.project_lookup import project_at

from ..scope_capabilities import ScopeCapabilityProjectProvider

PROJECT_QUERY_PARAM = "project"
PREPARING_REASON = "Still being set up"


def project_key(project: Project) -> str:
    return f"{project.owner.username}/{project.slug}"


def accessible_projects(user):
    if not getattr(user, "is_authenticated", False):
        return Project.objects.none()
    return (
        Project.objects.filter(Q(owner=user) | member_of_q(user))
        .select_related("owner")
        .distinct()
        .order_by("-updated_at")
    )


#: The identifiers ``hub.projects.create`` returns for a project; every
#: operation that takes a project accepts each of them.
IDENTIFIER_FORMS = ("id (owner~slug)", "uid (prj_<hex>)", "handle (owner/slug)")


def project_lookup(user, key: Optional[str]) -> Optional[dict]:
    """The ORM filter a project identifier names, or ``None`` if it names none.

    The one parser of project identifiers: the handle ``owner/slug``, the id
    ``owner~slug`` (the handle inside a path segment), the immutable uid
    ``prj_<hex>``, or a bare slug meaning the user's own project. It decides
    nothing about access; callers filter by what the user may reach.
    """
    if not isinstance(key, str) or not key.strip():
        return None
    key = key.strip()
    if key.startswith("prj_"):
        try:
            return {"uid": uuid.UUID(key[4:])}
        except ValueError:
            return None
    owner, _, slug = key.replace("~", "/").strip("/").rpartition("/")
    if not slug:
        return None
    return {"slug": slug, "owner__username": owner or getattr(user, "username", "")}


def named_project(projects, user, key: Optional[str]) -> Optional[Project]:
    """The one of ``projects`` an identifier names, or ``None``.

    ``<organisation>/<slug>``, the address of an organisation's project, names
    it too. Every answer keeps to the handle with the person's name.
    """
    lookup = project_lookup(user, key)
    if lookup is None:
        return None
    if "slug" in lookup:
        return project_at(projects, lookup["owner__username"], lookup["slug"])
    return projects.filter(**lookup).first()


def project_identifiers(project: Project) -> tuple[str, str, str]:
    """``(id, uid, handle)``: every identifier that names ``project``."""
    key = project_key(project)
    return key.replace("/", "~"), f"prj_{project.uid.hex}", key


def find_accessible_project(user, key: Optional[str]) -> Optional[Project]:
    """The project any identifier names, if ``user`` owns or shares it."""
    return named_project(accessible_projects(user), user, key)


def last_visited_project(user) -> Optional[Project]:
    profile = getattr(user, "profile", None)
    stored = getattr(profile, "last_active_repository", None)
    if stored is None:
        return None
    return accessible_projects(user).filter(pk=stored.pk).first()


def remember_last_visited(user, project: Project) -> None:
    profile = getattr(user, "profile", None)
    if profile is None or profile.last_active_repository_id == project.pk:
        return
    profile.last_active_repository = project
    profile.save(update_fields=["last_active_repository"])


def resolve_scoped_project(
    request, explicit: Optional[str] = None
) -> Optional[Project]:
    """The project a project-scope app opens: explicit URL project, else last visited."""
    user = request.user
    if explicit is None:
        explicit = request.GET.get(PROJECT_QUERY_PARAM)
    if explicit:
        return find_accessible_project(user, explicit)
    return last_visited_project(user)


def project_for_scope_app(request) -> Optional[Project]:
    """``resolve_scoped_project`` plus the hub's older default when nothing is stored."""
    if request.GET.get(PROJECT_QUERY_PARAM):
        return resolve_scoped_project(request)
    from apps.infra.project_app.services.project_utils import get_current_project

    project = resolve_scoped_project(request)
    if project is None:
        project = get_current_project(request)
        # The leaf picker shows the provider's last visited project as current.
        if project is not None and find_accessible_project(
            request.user, project_key(project)
        ):
            remember_last_visited(request.user, project)
    return project


class HubProjectProvider:
    """The SDK ``ProjectProvider`` over the hub's database.

    Also offers the SDK's optional ``ScopedProjectProvider`` capability
    (``current_scope`` / ``remember_scope`` over an explicit
    ``{"scope", "id"}`` pair), so project-scope leaves can advertise and
    persist an explicit All ("user", null id) selection. The committed
    selection lives on ``UserProfile.last_active_repository``: a project
    row means ``{"scope": "project", id}``, null means explicit-All.
    Stale (inaccessible) stored projects surface as unselected, never as
    a silent fallback.
    """

    #: Read by the SDK to word its unknown-project problem.
    identifier_forms = IDENTIFIER_FORMS

    def project_id(self, project: Project) -> str:
        return project_key(project)

    def canonical_project_id(self, request, selector: str) -> Optional[str]:
        """The listed id (``owner/slug``) of any identifier of an accessible project.

        The SDK's optional alias hook: it still checks the answer against this
        request's listing, so this never grants access on its own.
        """
        project = find_accessible_project(request.user, selector)
        return project_key(project) if project is not None else None

    def list_projects(self, request) -> list[ProjectEntry]:
        from .project_readiness import is_preparing

        entries = []
        for project in accessible_projects(request.user):
            # Listed but not offered while its creation is still running.
            preparing = is_preparing(project)
            entries.append(
                ProjectEntry(
                    id=project_key(project),
                    # The identifier, as on GitHub; the optional readable
                    # title is the small secondary line.
                    name=f"{project.owner.username}/{project.name}",
                    detail=project.title,
                    disabled=preparing,
                    disabled_reason=PREPARING_REASON if preparing else "",
                )
            )
        return entries

    def last_visited(self, request) -> Optional[str]:
        project = last_visited_project(request.user)
        return project_key(project) if project else None

    def remember(self, request, project_id: str) -> None:
        """Store a choice an app sends; a page that is only read stores none.

        Apps call this for every page with ``?project=``, also when a second
        tab loads itself again. ``OpenedProjectMiddleware`` has decided by then.
        """
        if request.method in ("GET", "HEAD"):
            return
        project = find_accessible_project(request.user, project_id)
        if project is not None:
            remember_last_visited(request.user, project)

    def current_scope(self, request):
        """The committed tagged selection, or None when unselected."""
        from scitex_sdk.ui.project_scope import ProjectSelection

        project = last_visited_project(request.user)
        if project is None:
            stored = getattr(
                getattr(request.user, "profile", None),
                "last_active_repository_id",
                None,
            )
            if stored is not None:
                return None  # stale projection: refuse, never fall back
            return ProjectSelection(scope="user", id=None)
        return ProjectSelection(scope="project", id=project_key(project))

    def remember_scope(self, request, selection) -> None:
        """Atomically commit one authorized tagged selection."""
        profile = getattr(request.user, "profile", None)
        if profile is None:
            return
        if selection.scope == "user":
            if profile.last_active_repository_id is not None:
                profile.last_active_repository = None
                profile.save(update_fields=["last_active_repository"])
            return
        project = find_accessible_project(request.user, selection.id)
        if project is None:
            # The SDK view pre-checks accessibility and returns 403 itself;
            # this is defence-in-depth so a direct provider call can never
            # commit an unreachable project. ValueError (not Http404):
            # the view only catches ValueError from _tagged_selection and
            # any other exception would surface as a 500, correctly loud.
            raise ValueError("project not accessible")
        remember_last_visited(request.user, project)


class AppAwareHubProjectProvider(ScopeCapabilityProjectProvider):
    """The host provider with explicit per-app scope capabilities."""

    def __init__(self):
        super().__init__(HubProjectProvider())


#: Where Live Paper takes a comment: its page and its Web API. A POST there
#: appends one comment to the paper's comment file and changes nothing else.
_COMMENT_ADDRESSES = frozenset(
    {"/apps/live-paper/api/comments", "/api/v1/live-paper/comments"}
)


def _adds_own_comment(request) -> bool:
    """Whether the request does nothing but add a comment in the user's own name."""
    if request.method != "POST" or request.path not in _COMMENT_ADDRESSES:
        return False
    try:
        sent = json.loads(request.body or b"{}")
    except ValueError:
        return False
    comment = sent.get("comment") if isinstance(sent, dict) else None
    author = comment.get("author") if isinstance(comment, dict) else None
    return not author or author == request.user.get_username()


class HubProjectStorage:
    """Where an authorized project's files live, and whether THIS request may write.

    The capability a project-scope app reads from ``SCITEX_PROJECT_STORAGE`` (see
    scitex-stats PR 113): the app imports the dotted path, instantiates the class with
    no arguments, then asks per request. Deliberately separate from
    :class:`HubProjectProvider` — that one is a picker, and its ``ProjectEntry.detail``
    is the project's readable title, display metadata that must never be read as a path.

    Two rules, both fail-closed:

    * **authorization first.** The project is resolved through
      ``find_accessible_project(request.user, project_id)`` — the same access-scoped
      lookup the picker lists from — so a project id this request cannot reach has no
      path at all, rather than falling back to a directory that happens to share its
      name.
    * **the owner's root, never the collaborator's.** The path is
      ``get_project_root_path(project.owner, project)``: a collaborator handed their
      own base path would silently open a same-named directory that belongs to them.

    Nothing here creates directories. ``get_project_root_path`` returns ``None`` for a
    project whose root is absent, and that ``None`` is passed through as "this project
    has no workspace yet" instead of being turned into one.
    """

    def project_path(self, project_id: str, request) -> Optional[str]:
        """The project's storage root, or ``None`` when this request has none."""
        project = self._authorized_project(project_id, request)
        if project is None:
            return None
        root = get_project_root_path(project.owner, project)
        return str(root) if root is not None else None

    def can_write(self, project_id: str, request) -> bool:
        """Reading is not writing: the project's own rule decides.

        A comment on the paper is a file for the app but an opinion for the
        project, so that one request asks for the right to comment.
        """
        project = self._authorized_project(project_id, request)
        if project is None:
            return False
        if project.can_edit(request.user):
            return True
        return _adds_own_comment(request) and bool(project.can_comment(request.user))

    def project_role(self, project_id: str, request) -> str:
        """What the person is here, in the words of ``ProjectAccess.role``.

        For what an app shows (scitex-sdk 0.5.39). The project's own rules answer,
        so a role never names more than the person may do.
        """
        project = self._authorized_project(project_id, request)
        if project is None:
            return "view"
        user = request.user
        if user == project.owner:
            return "owner"
        if project.can_manage(user):
            return "manage"
        if project.can_edit(user):
            return "edit"
        return "comment" if project.can_comment(user) else "view"

    def is_guest(self, request) -> bool:
        """Whether the account was only invited to shared projects."""
        from .guest_access import is_guest

        return is_guest(getattr(request, "user", None))

    @staticmethod
    def _authorized_project(project_id: Optional[str], request):
        """The project this request may act on, or ``None``.

        Authorization only: a missing identity, or a missing/blank project id, is a
        REFUSAL here rather than an exception — those are caller mistakes a request
        handler must survive, and the answer is the same as "not yours".

        Backend faults are NOT swallowed. A database error while resolving access, or a
        filesystem error while resolving the root, propagates: Django turns it into a
        500, which is the honest outcome for an infrastructure failure. Reporting one as
        "no project" would present a broken host as an unauthorized caller and send
        whoever is debugging it after the wrong bug.
        """
        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False):
            return None
        if not project_id:
            return None
        return find_accessible_project(user, project_id)
