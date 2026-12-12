"""Template context shared by project pages."""

from django.urls import Resolver404, resolve


def version_context(request):
    """Compatibility adapter for the shared installed-package context."""
    from config.context_processors import scitex_version

    return scitex_version(request)


def project_context(request):
    """Resolve URL project context without manufacturing an anonymous identity."""
    project = None
    # Native apps also have two path segments. Ask the URL owner instead of
    # interpreting /apps/live-paper/ (or /accounts/settings/) as a repository.
    match = getattr(request, "resolver_match", None)
    if match is None:
        try:
            match = resolve(request.path_info)
        except Resolver404:
            match = None
    if match is not None and "project_app" in match.app_names:
        username = match.kwargs.get("username")
        project_slug = match.kwargs.get("slug")
        if username and project_slug:
            # Only a project this request may VIEW reaches the template
            # context. Every page (the 404 page included) renders `project`
            # into its <title>, so binding a private project here told a
            # stranger it exists and what it is called, even on the 404 that
            # is meant to hide it. Same rule as the page itself.
            from django.http import Http404

            from apps.infra.project_app.decorators import visible_project_or_404

            try:
                project = visible_project_or_404(request, username, project_slug)
            except Http404:
                project = None

    if request.user.is_authenticated:
        default_project_url = f"/{request.user.username}/default"
    else:
        default_project_url = "/auth/signup/"

    return {
        "project": project,
        "guest_project_url": default_project_url,
        "default_project_url": default_project_url,
        "is_guest_session": False,
    }


def guest_context(request):
    """``is_guest_account``: the signed-in account may use only shared projects.

    Templates use it to leave out the widgets a guest cannot use (AI chat,
    console jobs, feedback): their background calls would only collect 403s
    from GuestAccessMiddleware.
    """
    from apps.infra.project_app.services.guest_access import is_guest

    return {"is_guest_account": is_guest(getattr(request, "user", None))}

