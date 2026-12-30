"""The skills pages: every text of every public skill, also as plain text and files.

::

    /docs/skills/                                all packages with skills
    /docs/skills/index.md                        ... as plain text
    /docs/skills/all.zip                         every skill in one file
    /docs/skills/<dist>/                         one package, its first text open
    /docs/skills/<dist>/index.md                 the list of its texts
    /docs/skills/<dist>/<namespace>.md           a whole skill as one text
    /docs/skills/<dist>/<namespace>.zip          a whole skill, all its files
    /docs/skills/<dist>/<namespace>/<name>/      one text, beside the list of all
    /docs/skills/<dist>/<namespace>/<name>.md    ... as plain text

``<name>`` may have folders in it. No page here needs a sign-in.
"""

from __future__ import annotations

from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils.cache import patch_cache_control
from django.views.decorators.http import require_safe

from ..services import skill_library as library
from .api_reference import _distribution

_MAX_AGE = 3_600


def _found(make, *args):
    try:
        return make(*args)
    except (LookupError, ValueError) as exc:
        raise Http404("No such skill") from exc


def _base() -> str:
    from ..services import api_catalog

    return api_catalog.base_url()


def _send(body, kind: str, page: str = "", filename: str = ""):
    """A text or a file that is the same for everybody."""
    response = HttpResponse(body, content_type=kind)
    response["X-Content-Type-Options"] = "nosniff"
    if page:
        response["Link"] = f'<{_base()}{page}>; rel="canonical"'
    if filename:
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
    patch_cache_control(response, public=True, max_age=_MAX_AGE)
    return response


def _text(body: str, page: str):
    return _send(body, "text/markdown; charset=utf-8", page=page)


@require_safe
def skills_home(request):
    return render(
        request,
        "public_app/pages/skills_home.html",
        {"skill_packages": library.public_packages()},
    )


@require_safe
def skills_home_text(request):
    return _text(library.packages_text(_base()), library.ROOT)


@require_safe
def all_skills_archive(request):
    return _send(
        library.all_skills_archive(), "application/zip", filename="scitex-skills.zip"
    )


@require_safe
def skills_index(request, distribution):
    """One package: its first text, beside the list of all of them."""
    from ..services import api_catalog

    owner = _distribution(distribution)
    if owner != distribution:
        return redirect("public_app:skills_index", distribution=owner, permanent=True)
    skills = _found(library.package_skills, owner)
    if not skills:
        if api_catalog.package(owner, request.user) is None:
            raise Http404("No installed skills for this package")
        return _reader(request, owner, skills, None, "")
    first = next((s for s in skills if s["namespace"] == owner), skills[0])
    return _reader(request, owner, skills, first, first["pages"][0]["name"])


@require_safe
def skills_index_text(request, distribution):
    owner = _distribution(distribution)
    return _text(
        _found(library.package_text, owner, _base()), f"{library.ROOT}{owner}/"
    )


@require_safe
def skill_page(request, distribution, namespace, name):
    owner = _distribution(distribution)
    skills = _found(library.package_skills, owner)
    skill = next((s for s in skills if s["namespace"] == namespace), None)
    if skill is None:
        raise Http404("No such skill")
    return _reader(request, owner, skills, skill, name)


def _reader(request, owner, skills, skill, name):
    from scitex_sdk.app.api_catalog import api_docs_path

    from ..services import api_catalog

    context = {
        "current_distribution": owner,
        "skills": skills,
        "skill": skill,
        "other_packages": [
            row for row in library.public_packages() if row["name"] != owner
        ],
        "api_path": api_docs_path(owner)
        if api_catalog.package(owner, request.user)
        else "",
    }
    if skill is not None:
        text = _found(library.read_installed_skill, owner, skill["namespace"], name)
        context |= {
            "text": text,
            "page": next(p for p in skill["pages"] if p["name"] == name),
            "text_html": library.page_html(skill, text),
        }
    return render(request, "public_app/pages/skills_reader.html", context)


@require_safe
def skill_page_text(request, distribution, namespace, name):
    owner = _distribution(distribution)
    text = _found(library.read_installed_skill, owner, namespace, name)
    return _text(text["content"], library.page_path(owner, namespace, name))


@require_safe
def skill_text(request, distribution, namespace):
    skill = _found(library.find_skill, _distribution(distribution), namespace)
    return _text(library.skill_text(skill), skill["pages"][0]["href"])


@require_safe
def skill_archive(request, distribution, namespace):
    skill = _found(library.find_skill, _distribution(distribution), namespace)
    return _send(
        library.skill_archive(skill), "application/zip", filename=f"{namespace}.zip"
    )


@require_safe
def skill_root(request, distribution, namespace):
    skill = _found(library.find_skill, _distribution(distribution), namespace)
    return redirect(skill["pages"][0]["href"])


# EOF
