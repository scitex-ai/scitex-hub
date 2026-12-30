"""Plugin apps' manifest texts, marked for the Hub's catalog.

Plugin apps (scitex-dataset, scitex-stats, scitex-clew, scitex-agent-container,
scitex-cards) ship their ``manifest.json`` in their own package, outside this
repository, so ``makemessages`` cannot see their label and ``ai_hint``; listing
them here keeps the Japanese entries in ``locale/ja``.
``workspace_app.capabilities.app_rows`` translates them at request time (the
agent panel's 「ここでできること」 list).
"""

from django.utils.translation import gettext_noop, pgettext_noop

# The app's label and ai_hint: the pane's app rows
# (``capabilities.app_rows``) translate them at request time.
APP_STRINGS = (
    pgettext_noop("app name", "Dataset"),
    gettext_noop(
        "Dataset app: search public datasets, see licence/citation/snippet, record a dataset in a project (sources.json) and fetch it via the shared cache, list the project's public datasets and which scripts read them, inspect curated AI-for-science datasets."
    ),
    pgettext_noop("app name", "Stats"),
    gettext_noop(
        "Stats app: run statistical tests (t-test, Mann-Whitney, ANOVA, Kruskal-Wallis, correlations, chi-square) with effect sizes and APA-style output."
    ),
    pgettext_noop("app name", "Clew"),
    gettext_noop(
        "Verification system: trace manuscript claims (statistics, figures, tables) back through computational chains to source data."
    ),
    pgettext_noop("app name", "Agent Container"),
    gettext_noop("Scoped fleet status for SciTeX agents"),
    pgettext_noop("app name", "Cards"),
    gettext_noop("Dependency-graph view of the scitex-cards task store"),
)
