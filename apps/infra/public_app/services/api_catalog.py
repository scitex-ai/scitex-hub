"""The operations this Hub serves, as the SDK's API catalogue.

One source for the per-page "API" control in the header and the Web API
docs page: the docks this Hub admits (its own ``hub`` dock plus every
trusted leaf), turned into catalogue entries by
``scitex_sdk.app.api_catalog``. Nothing here restates a method, path, scope
or example; the SDK derives them from each operation.

Which operations a page shows is the SDK's ``page_operations`` rule applied
to the page's app (manifest ``actions[].operation``, then the API package
named like the app).
"""

from __future__ import annotations

from urllib.parse import urlencode

DOCS_PATH = "/docs/web-api/"
#: Catalogues by base URL (a handful per process: one per host name served).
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


def base_url_of(request) -> str:
    """The origin examples should call: the host the reader is on."""
    if request is None:
        from django.conf import settings

        return str(getattr(settings, "SITE_URL", "")).rstrip("/")
    return f"{request.scheme}://{request.get_host()}"


def catalog(base_url: str) -> dict:
    """The SDK catalogue of this Hub, with examples for ``base_url`` (cached)."""
    if base_url not in _CATALOGS:
        from scitex_sdk.app.api_catalog import build_catalog

        _CATALOGS[base_url] = build_catalog(_sources(), base_url=base_url)
    return _CATALOGS[base_url]


def docs_url(entry: dict) -> str:
    """Where an operation is documented on the Web API docs page."""
    query = (
        urlencode({"package": entry["distribution"]}) if entry["distribution"] else ""
    )
    return f"{DOCS_PATH}?{query}#{entry['operation_id']}"


def page_entries(path: str, base_url: str) -> list:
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
    key = (base_url, module.name)
    if key not in _PAGES:
        index = entries_by_id(catalog(base_url))
        _PAGES[key] = [
            {**entry, "docs_url": docs_url(entry)}
            for entry in page_operations(
                index,
                app=module.name,
                declared=declared_operations(module.actions),
            )
        ]
    return _PAGES[key]


def packages_for(selected: str, base_url: str) -> list:
    """Catalogue packages, only the ``selected`` distribution's when named."""
    rows = catalog(base_url)["packages"]
    if selected:
        rows = [row for row in rows if row["distribution"] == selected]
    return rows


def reset() -> None:
    """Forget the cached catalogues (tests, and after admitting a dock)."""
    _CATALOGS.clear()
    _PAGES.clear()


# EOF
