"""The Hub as API dispatcher: every provider's operations, aggregated.

Each package provides its own operations (scitex-sdk ``scitex.apis``
plugins; rule API-P001). The Hub only admits them and builds the SDK
catalogue from them (``scitex_sdk.app.api_catalog.build_catalog``): one
section per providing distribution. Nothing here restates a method, path,
scope or example, and the docs URLs come from the SDK too
(``api_docs_path`` / ``skill_docs_path``, rule API-P004).

Which operations a page shows is the SDK's ``page_operations`` rule applied
to the page's app (manifest ``actions[].operation``, then the API package
named like the app); a page with none shows no API control (API-P003).
Examples use this deployment's canonical public address (``SITE_URL``),
not whichever host name a request came in on (API-P005).
"""

from __future__ import annotations

#: Catalogues by base URL (one per process in practice: the canonical one).
_CATALOGS: dict = {}
#: Page entries by (base URL, app name).
_PAGES: dict = {}


def _sources() -> list:
    """``(distribution, plugin)`` of every dock this Hub admits."""
    from scitex_sdk.app.api_serve import admitted_plugins

    from apps.infra.hub_api import HUB_REF, PLUGIN

    sources = [(HUB_REF.distribution, PLUGIN)]
    sources += [(ref.distribution, plugin) for ref, plugin in admitted_plugins()]
    return sources


def base_url() -> str:
    """This deployment's canonical public address, for every example."""
    from django.conf import settings

    return str(getattr(settings, "SITE_URL", "") or "").rstrip("/")


def catalog() -> dict:
    """The SDK catalogue of this Hub (cached per process)."""
    base = base_url()
    if base not in _CATALOGS:
        from scitex_sdk.app.api_catalog import build_catalog

        _CATALOGS[base] = build_catalog(_sources(), base_url=base)
    return _CATALOGS[base]


def packages() -> list:
    """Every section (one per providing distribution), sorted by package."""
    return catalog()["packages"]


def package(distribution: str) -> dict | None:
    """The section of ``distribution``; ``None`` if it provides no operations."""
    return next((p for p in packages() if p["distribution"] == distribution), None)


def entry(distribution: str, operation_id: str) -> dict | None:
    """One operation of ``distribution``'s section, or ``None``."""
    section = package(distribution)
    if section is None:
        return None
    return next(
        (e for e in section["operations"] if e["operation_id"] == operation_id), None
    )


def served_distributions() -> set:
    return {p["distribution"] for p in packages()}


def docs_url_for(distribution: str) -> str:
    """Where a distribution is documented: its API section when it provides
    operations, else its skills (never an empty page)."""
    from scitex_sdk.app.api_catalog import api_docs_path, skill_docs_path

    if distribution in served_distributions():
        return api_docs_path(distribution)
    return skill_docs_path(distribution)


def page_entries(path: str) -> list:
    """The catalogue entries of the page at ``path`` (empty: show nothing)."""
    from scitex_sdk.app.api_catalog import (
        declared_operations,
        entries_by_id,
        page_operations,
    )

    from apps.infra.workspace_app import capabilities

    try:
        module = capabilities.current_app(path)
    except LookupError:
        module = None
    if module is None:
        return []
    key = (base_url(), module.name)
    if key not in _PAGES:
        _PAGES[key] = page_operations(
            entries_by_id(catalog()),
            app=module.name,
            declared=declared_operations(module.actions),
        )
    return _PAGES[key]


def page_docs_url(path: str) -> str:
    """The docs page the SDK ``AppHeader`` "API" action links to on ``path``:
    the section of the page's first operation, or ``""`` (no action)."""
    entries = page_entries(path)
    return package(entries[0]["distribution"])["docs_path"] if entries else ""


def reset() -> None:
    """Forget the cached catalogues (tests, and after admitting a dock)."""
    _CATALOGS.clear()
    _PAGES.clear()


# EOF
