"""Every page of the documentation as plain Markdown, at ``/docs/<name>.md``.

For AI agents and programs that meet SciTeX for the first time: no sign-in, no
page frame, and one list of everything at ``/docs/index.md``. The texts are the
pages themselves, turned into Markdown when they are asked for.
"""

from __future__ import annotations

from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_safe

from . import views


def _pages() -> list:
    """The pages anybody may read: not those of an app made for one customer."""
    from apps.infra.public_app.services.installed_skill_docs import is_public_package

    from ._app_docs import register_installed_app_docs

    register_installed_app_docs(views.DOCS_PAGES, views._PAGES_BY_SLUG)
    return [
        page
        for page in views.DOCS_PAGES
        if "distribution" not in page or is_public_package(page["distribution"])
    ]


def text_paths() -> list:
    """The addresses of all of them, for the sitemap."""
    return ["/docs/index.md", *(f"/docs/{page['slug']}.md" for page in _pages())]


def _base() -> str:
    from apps.infra.public_app.services import api_catalog

    return api_catalog.base_url()


def _send(body: str):
    response = HttpResponse(body, content_type="text/markdown; charset=utf-8")
    response["X-Content-Type-Options"] = "nosniff"
    # The language hangs on a cookie, or on ?lang= in the address.
    patch_vary_headers(response, ("Cookie",))
    return response


@require_safe
def docs_index_text(request):
    base = _base()
    lines = [
        "# SciTeX documentation",
        "",
        "> Every page as plain text, to read without an account.",
        "",
        f"New here? Read {base}/docs/start-here.md first. "
        "Japanese: add `?lang=ja` to an address.",
        "",
    ]
    for section in views.get_docs_sections(_pages()):
        lines += [f"## {section['label']}", ""]
        lines += [
            f"- [{page['label']}]({base}/docs/{page['slug']}.md)"
            for page in section["pages"]
        ]
        lines.append("")
    lines += [
        "## More",
        "",
        f"- [Skills]({base}/docs/skills/index.md): how to use each package, "
        "written for AI agents",
        f"- [Web API and MCP]({base}/llms.txt): how to sign in and every operation",
        "",
    ]
    return _send("\n".join(lines))


@require_safe
def docs_text(request, slug):
    if slug in views.MOVED_PAGES:
        return redirect(f"/docs/{views.MOVED_PAGES[slug]}.md", permanent=True)
    page = next((page for page in _pages() if page["slug"] == slug), None)
    if page is None:
        raise Http404("No such page")
    return _send(views._export_single_page(request, page))


# EOF
