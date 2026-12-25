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

An API kept to an audience (``apps_app.services.app_audience``) is listed only
for the people it is for. Every function takes the ``user`` it lists for;
without one it lists what anybody may see.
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


def _with_facts(document: dict, sources: list) -> dict:
    """*document* with what each operation is about, needs, makes, changes and
    costs (:mod:`apps.infra.hub_api.tool_facts`), and what the words mean."""
    from scitex_sdk.app.api_ops import operations

    from apps.infra.hub_api import tool_facts

    facts = {
        op.operation_id: tool_facts.of_operation(op).as_dict()
        for _distribution, plugin in sources
        for op in operations(plugin)
    }
    for section in document["packages"]:
        for entry in section["operations"]:
            entry["facts"] = facts[entry["operation_id"]]
    return {**document, "fact_words": dict(tool_facts.WORDS)}


def _everything() -> dict:
    """The SDK catalogue of all this Hub serves (cached per process)."""
    base = base_url()
    if base not in _CATALOGS:
        from scitex_sdk.app.api_catalog import build_catalog

        sources = _sources()
        _CATALOGS[base] = _with_facts(build_catalog(sources, base_url=base), sources)
    return _CATALOGS[base]


def _hidden(names, user) -> frozenset:
    from apps.workspace.apps_app.services.app_audience import hidden_api_packages

    return hidden_api_packages(names, user)


def catalog(user=None) -> dict:
    """The SDK catalogue of what ``user`` can reach (anybody, when ``None``).

    ``grammar.packages`` names the packages listed here; the SDK's own list
    has every package name there is, served or not.
    """
    full = _everything()
    hidden = _hidden([p["package"] for p in full["packages"]], user)
    listed = [p for p in full["packages"] if p["package"] not in hidden]
    grammar = {**full["grammar"], "packages": [p["package"] for p in listed]}
    return {**full, "grammar": grammar, "packages": listed}


def packages(user=None) -> list:
    """Every section (one per providing distribution), sorted by package."""
    return catalog(user)["packages"]


def package(distribution: str, user=None) -> dict | None:
    """The section of ``distribution``; ``None`` if it provides no operations."""
    return next((p for p in packages(user) if p["distribution"] == distribution), None)


def entry(distribution: str, operation_id: str, user=None) -> dict | None:
    """One operation of ``distribution``'s section, or ``None``."""
    section = package(distribution, user)
    if section is None:
        return None
    return next(
        (e for e in section["operations"] if e["operation_id"] == operation_id), None
    )


def served_distributions(user=None) -> set:
    return {p["distribution"] for p in packages(user)}


def docs_url_for(distribution: str, user=None) -> str:
    """Where a distribution is documented: its API section when it provides
    operations, else its skills (never an empty page)."""
    from scitex_sdk.app.api_catalog import api_docs_path, skill_docs_path

    if distribution in served_distributions(user):
        return api_docs_path(distribution)
    return skill_docs_path(distribution)


def page_entries(path: str, user=None) -> list:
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
            entries_by_id(_everything()),
            app=module.name,
            declared=declared_operations(module.actions),
        )
    entries = _PAGES[key]
    if not entries:
        return []
    hidden = _hidden({e["package"] for e in entries}, user)
    return [e for e in entries if e["package"] not in hidden]


def page_docs_url(path: str, user=None) -> str:
    """The docs page the SDK ``AppHeader`` "API" action links to on ``path``:
    the section of the page's first operation, or ``""`` (no action)."""
    from scitex_sdk.app.api_catalog import api_docs_path

    entries = page_entries(path, user)
    return api_docs_path(entries[0]["distribution"]) if entries else ""


def reset() -> None:
    """Forget the cached catalogues (tests, and after admitting a dock)."""
    _CATALOGS.clear()
    _PAGES.clear()


# EOF
