"""Guest access gate: the fail-closed allowlist of what a guest may reach."""

from __future__ import annotations

import json

from django.urls import Resolver404, resolve

# ---------------------------------------------------------------------------
# the gate: what may a guest account reach?
# ---------------------------------------------------------------------------

#: Self-service routes a guest keeps: sign in/out, password, email, theme,
#: profile, and deleting its own account. (namespace, url_name)
ACCOUNT_ROUTES = frozenset(
    {
        ("auth_app", name)
        for name in (
            "signin",
            "login",
            "logout",
            "signout",
            "forgot_password",
            "reset_password",
            "verify_email",
            "delete_account",
            "api_verify_email",
            "api_resend_otp",
            "api_check_username",
            "api_check_email",
            "api_verify_credentials",
            "api_save_theme",
            "api_get_theme",
            "api_whoami",
        )
    }
    | {
        ("accounts_app", name)
        for name in (
            "settings",
            "profile",
            "profile_edit",
            "appearance",
            "keyboard_shortcuts",
            "account",
            "privacy_settings",
            "keymap_api",
        )
    }
    | {
        ("", name)
        for name in (
            "guest_home",
            "guest_invite",
            "guest_signup",
            "guest_upgrade",
            # the browser's own CSP violation reports
            "csp_report",
            # the guest's own passkeys, authenticator app and recovery codes
            "account_reauthenticate",
            "account_request_reauthentication_code",
            "account_confirm_reauthentication_code",
            "mfa_index",
            "mfa_reauthenticate",
            "mfa_reauthenticate_webauthn",
            "mfa_list_webauthn",
            "mfa_add_webauthn",
            "mfa_edit_webauthn",
            "mfa_remove_webauthn",
            "mfa_activate_totp",
            "mfa_deactivate_totp",
            "mfa_view_recovery_codes",
            "mfa_generate_recovery_codes",
            "mfa_download_recovery_codes",
        )
    }
)

#: Public, non-product first route segments a guest may read (the signup
#: funnel's exempt set minus everything account-, billing- or staff-shaped).
_NOT_FOR_GUESTS = frozenset({"accounts", "auth", "oauth", "billing", "admin", "staff"})

#: Project pages a guest may READ (GET/HEAD) in a project it was invited to.
PROJECT_READ_ROUTES = frozenset(
    {
        "detail",
        "api_file_tree",
        "file_view",
        "file_history",
        "commit_detail",
        "tree_root",
        "tree_browse",
        "directory_browse",
        "api_git_status",
        "api_git_history",
        "api_git_diff",
        "archive_zip",
        "issue_list",
        "issue_detail",
        "issue_labels",
        "issue_milestones",
        "issue_api_search",
        "review_list",
        "review_detail",
    }
)

#: Project pages a COMMENTER guest may additionally use, including writes:
#: issues, their comments, and the tickets and replies of a review.
PROJECT_COMMENT_ROUTES = frozenset(
    {
        "issue_create",
        "issue_comment_create",
        "issue_api_comment",
        "review_list",
        "review_detail",
    }
)

#: Project pages an EDITOR guest may additionally use, including writes.
PROJECT_EDIT_ROUTES = PROJECT_COMMENT_ROUTES | frozenset(
    {
        "file_view",
        "new_file",
        "upload_files",
        "api_file_create",
        "api_file_delete",
        "api_file_rename",
        "api_file_copy",
        "api_file_move",
        "api_file_upload",
        "api_file_upload_url",
        "api_git_stage",
        "api_git_unstage",
        "api_git_discard",
        "api_git_commit",
        "api_git_stage_all",
        "api_git_unstage_all",
    }
)

#: What a permission level adds to reading. A level not named here adds nothing.
_ROUTES_OF_LEVEL = {
    "comment": PROJECT_COMMENT_ROUTES,
    "write": PROJECT_EDIT_ROUTES,
    "admin": PROJECT_EDIT_ROUTES,
}

#: ``?mode=`` values of the project page a guest may open (``code`` opens a
#: console, the others open leaf apps with their own compute).
_GUEST_DETAIL_MODES = frozenset({"", "overview"})

_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class Decision:
    __slots__ = ("allowed", "reason", "project", "redirect_home")

    def __init__(self, allowed, reason, project=None, redirect_home=False):
        self.allowed = allowed
        self.reason = reason
        self.project = project
        self.redirect_home = redirect_home

    def __repr__(self):  # pragma: no cover - debugging aid
        return f"Decision({self.allowed}, {self.reason!r})"


def _guest_membership(user, owner_slug, slug):
    """The guest's live membership in ``/<owner_slug>/<slug>/``, else ``None``."""
    from apps.infra.project_app.models import ProjectMembership
    from apps.infra.project_app.models.repository.project import active_membership_q

    for membership in ProjectMembership.objects.filter(
        active_membership_q(), user=user
    ).select_related("project", "project__owner", "project__org_owner"):
        project = membership.project
        if project.slug != slug:
            continue
        if owner_slug in (project.owner.username, project.effective_owner_slug):
            return membership
    return None


_PROJECT_MENU = "/api/project/scope/"


def guest_request_decision(request) -> Decision:
    """Fail-closed: may this guest account's request proceed?"""
    from apps.infra.accounts_app.funnel import (
        ASSET_PREFIXES,
        EXEMPT_MOUNTS,
        _first_segment,
    )

    path = request.path
    try:
        match = resolve(path)
    except Resolver404:
        if path.startswith(ASSET_PREFIXES):
            return Decision(True, "asset")
        return Decision(False, "unresolved")

    namespace = match.namespace or ""
    name = match.url_name or ""
    if (namespace, name) in ACCOUNT_ROUTES:
        return Decision(True, "account")
    if name == "root" and not namespace:
        return Decision(False, "root", redirect_home=True)

    project = _app_page_to_look_at(request)
    if project is not None:
        return Decision(True, "app_page", project)

    namespaces = match.namespaces or []
    if namespaces and namespaces[0] == "project_app":
        return _project_decision(request, match)
    if (namespace, name) == ("workspace_api", "file_content"):
        return _file_content_decision(request)
    if (namespace, name) == ("workspace_api", "save_file"):
        return _save_file_decision(request)
    if path == _PROJECT_MENU and request.method in _SAFE_METHODS:
        # The project menu of an app's page: it lists the projects one is in.
        return Decision(True, "project_menu")

    segment = _first_segment(match.route)
    if segment in EXEMPT_MOUNTS and segment not in _NOT_FOR_GUESTS:
        # Public pages are read-only for a guest; choosing a language is the
        # one harmless form post among them.
        if request.method in _SAFE_METHODS or segment == "i18n":
            return Decision(True, "public")
    return Decision(False, "not_for_guests")


#: The app that shows the papers other apps made.
_PAPERS = "live-paper"


def _app_page_to_look_at(request):
    """The invited project whose app page this is (apps_app.look_only), or None."""
    from apps.workspace.apps_app.services.app_audience import app_for_path
    from apps.workspace.apps_app.services.look_only import may_look, may_look_at_paper

    if not request.path.startswith("/apps/"):
        return None
    app = app_for_path(request.path)
    if not app:
        return None
    if app == _PAPERS:
        return may_look_at_paper(request)
    return may_look(request, app)


def _project_decision(request, match) -> Decision:
    kwargs = match.kwargs or {}
    owner_slug = kwargs.get("username")
    slug = kwargs.get("slug")
    if not owner_slug or not slug:
        return Decision(False, "profile_page")  # /<user>/, org settings, ...
    membership = _guest_membership(request.user, owner_slug, slug)
    if membership is None:
        return Decision(False, "not_invited")
    project = membership.project
    namespaces = match.namespaces or []
    name = match.url_name or ""

    # The read-only Live Paper of an invited project.
    if len(namespaces) > 1 and namespaces[1] == "public_live_paper":
        if request.method in _SAFE_METHODS:
            return Decision(True, "live_paper", project)
        return Decision(False, "read_only", project)
    if len(namespaces) > 1:
        return Decision(False, "not_for_guests", project)

    # The project page opens the read-only viewer only. ``?mode=`` opens a
    # console or a leaf app with its own compute; ``?view=`` opens the
    # signed-in workspace shell. Neither is for guests.
    if name == "detail" and (
        request.GET.get("mode", "") not in _GUEST_DETAIL_MODES
        or request.GET.get("view")
    ):
        return Decision(False, "mode_not_for_guests", project)

    more = _ROUTES_OF_LEVEL.get(membership.permission_level, frozenset())
    if request.method in _SAFE_METHODS:
        if name in PROJECT_READ_ROUTES or name in more:
            return Decision(True, "project_read", project)
        return Decision(False, "not_for_guests", project)
    if name in more:
        return Decision(True, "project_write", project)
    return Decision(False, "not_for_guests" if more else "read_only", project)


def _live_membership(user, project_id: int):
    """The guest's live membership in the project with this id, else ``None``."""
    from apps.infra.project_app.models import ProjectMembership
    from apps.infra.project_app.models.repository.project import active_membership_q

    return (
        ProjectMembership.objects.filter(
            active_membership_q(), user=user, project_id=project_id
        )
        .select_related("project")
        .first()
    )


def _save_file_decision(request) -> Decision:
    """The file editor's "Save", for a guest who may change the project's files.

    Such a guest could replace every file by an upload already; the editor's own
    button was refused. The view checks the right to change files again.
    """
    if request.method != "POST":
        return Decision(False, "not_for_guests")
    try:
        project_id = int(json.loads(request.body)["project_id"])
    except (KeyError, TypeError, ValueError):
        return Decision(False, "not_invited")
    membership = _live_membership(request.user, project_id)
    if membership is None:
        return Decision(False, "not_invited")
    if _ROUTES_OF_LEVEL.get(membership.permission_level) is not PROJECT_EDIT_ROUTES:
        return Decision(False, "read_only", membership.project)
    return Decision(True, "project_write", membership.project)


def _file_content_decision(request) -> Decision:
    """The read-only file viewer's one API: GET, for an invited project only.

    ``/api/workspace/file-content/<path>?project_id=N`` is what the project
    page's viewer pane calls; the view itself checks membership again.
    """
    if request.method not in _SAFE_METHODS:
        return Decision(False, "read_only")
    project_id = request.GET.get("project_id", "")
    if not project_id.isdigit():
        return Decision(False, "not_invited")
    membership = _live_membership(request.user, int(project_id))
    if membership is None:
        return Decision(False, "not_invited")
    return Decision(True, "project_read", membership.project)
