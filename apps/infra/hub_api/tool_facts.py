"""What each tool is about, what it needs, makes, changes and costs.

The one place for it. The search (:mod:`.find_tools`), ``/llms.txt``, the
operation catalogue and the chat read it from here.

Most is derived from the operation itself (``scitex.apis``: package, resource,
verb, access, compute cost) and from the price list. :data:`RESOURCES` adds, per
resource, only what an operation does not say: the subject, what it needs and
what it makes; :data:`OPERATIONS` the few operations that differ from their
resource. An operation of a package that nobody described has the facts of its
package (:data:`PACKAGES`); one of the Hub's own is named by
``tests/apps/hub_api/test_tool_facts.py``.

The words are the ones of Clew's graph and of its claim types (scitex-clew: file,
script, run, claim; statistic, figure, table), so that a tool, a claim and the
file behind it are called the same everywhere. A few things are not nodes of
that graph and have a plain word: project, paper, citation, source, account.
"""

from __future__ import annotations

import dataclasses

#: Every word a fact may use, and what it means.
WORDS = {
    "project": "a project with its folders",
    "file": "a file of a project",
    "source": "something from outside: a public dataset, a web page",
    "script": "code",
    "run": "one execution of code, and its record",
    "claim": "a statement or number of a paper, linked to what produced it",
    "statistic": "a calculated number",
    "figure": "a picture of data, or a diagram",
    "table": "rows and columns",
    "citation": "a published paper and its reference entry",
    "paper": "the user's own paper: its text, PDF and reviews",
    "account": "the person's account: plan, money, keys, notifications",
    "service": "this service itself: its pages, tools and API",
}
#: Whom a change reaches.
NOTHING, PROJECT, OTHERS, ACCOUNT = "nothing", "project", "others", "account"
FREE, COMPUTE, MONEY = "free", "compute", "money"


@dataclasses.dataclass(frozen=True)
class Facts:
    """The facts of one tool, in the words of :data:`WORDS`."""

    about: tuple[str, ...] = ()
    needs: tuple[str, ...] = ()
    makes: tuple[str, ...] = ()
    #: ``nothing`` (it reads or calculates), ``project``, ``others`` (somebody
    #: else sees or gets it) or ``account``.
    changes: str = NOTHING
    #: ``free``, ``compute`` (metered compute) or ``money`` (a price per call).
    cost: str = FREE
    #: Whether the change can be taken back; ``None``: there is none.
    undo: bool | None = None

    def as_dict(self) -> dict:
        """The facts as JSON; ``undo`` only for a tool that changes something."""
        said = {
            "about": list(self.about),
            "needs": list(self.needs),
            "makes": list(self.makes),
            "changes": self.changes,
            "cost": self.cost,
        }
        return said if self.undo is None else {**said, "undo": self.undo}


def _row(about: str, needs: str = "", makes: str = "") -> tuple:
    return tuple(tuple(part.split()) for part in (about, needs, makes))


#: ``package.resource`` -> (about, needs, makes).
RESOURCES = {
    "clew.claims": _row("claim", "project"),
    "compute.jobs": _row("run script", "project script", "run"),
    "dataset.cache-entries": _row("source", "source"),
    "dataset.curated-datasets": _row("source", "", "source"),
    "dataset.datasets": _row("source", "", "source"),
    "dataset.jobs": _row("source run", "run"),
    "dataset.project-datasets": _row("source file", "project"),
    "figrecipe.figures": _row("figure", "", "figure"),
    "hub.academic-eligibilities": _row("account"),
    "hub.artifact-openers": _row("file service", "file"),
    "hub.assistant-confirmations": _row("service"),
    "hub.assistant-months": _row("account project", "project"),
    "hub.assistant-settings": _row("account service"),
    "hub.capabilities": _row("service"),
    "hub.changes": _row("service"),
    "hub.credit-entries": _row("account"),
    "hub.credits": _row("account"),
    "hub.docks": _row("service"),
    "hub.events": _row("account"),
    "hub.files": _row("file", "project file"),
    "hub.image-versions": _row("project service", "project"),
    "hub.password-rules": _row("account"),
    "hub.passwords": _row("account"),
    "hub.prices": _row("account"),
    "hub.projects": _row("project", "project"),
    "hub.push-subscriptions": _row("account"),
    "hub.review-replies": _row("paper", "paper"),
    "hub.reviews": _row("paper claim", "paper"),
    "hub.spend-caps": _row("account"),
    "hub.start-overs": _row("project file", "project"),
    "hub.submissions": _row("paper", "project paper"),
    "hub.tokens": _row("account"),
    "hub.uploads": _row("file", "project", "file"),
    "hub.usage-totals": _row("account"),
    "hub.users": _row("account"),
    "live-paper.citations": _row("citation paper", "project paper"),
    "live-paper.claims": _row("claim paper", "project paper"),
    "live-paper.comments": _row("paper", "project paper"),
    "live-paper.papers": _row("paper", "project paper"),
    "scholar.bibtex-entries": _row("citation", "citation", "citation"),
    "scholar.papers": _row("citation", "", "citation"),
    "sdk.skills": _row("service"),
    "stats.bootstrap-cis": _row("statistic", "table", "statistic"),
    "stats.corrections": _row("statistic", "statistic", "statistic"),
    "stats.descriptives": _row("statistic table", "table", "statistic"),
    "stats.effect-sizes": _row("statistic", "table", "statistic"),
    "stats.power-analyses": _row("statistic", "", "statistic"),
    "stats.tests": _row("statistic", "table", "statistic"),
    "web.searches": _row("source", "", "source"),
    "web.sources": _row("source", "project", "source file"),
    "writer.compiles": _row("paper", "paper file", "paper"),
    "writer.jobs": _row("paper run", "run"),
}

#: The operations that differ from their resource's row.
OPERATIONS = {
    "clew.claims.create": _row("claim", "project file run", "claim"),
    "dataset.project-datasets.create": _row("source file", "project source", "file"),
    "dataset.project-datasets.fetch": _row("source file", "project source", "file"),
    "hub.files.create": _row("file", "project", "file"),
    "hub.files.list": _row("file project", "project"),
    "hub.projects.create": _row("project", "", "project"),
    "hub.projects.list": _row("project"),
    "hub.projects.validate": _row("project"),
    "stats.tests.get": _row("statistic"),
    "stats.tests.list": _row("statistic"),
    "stats.tests.recommend": _row("statistic", "table"),
}

#: An operation without a row above has the facts of its package: a package may
#: bring a new one with any release.
PACKAGES = {
    "clew": _row("claim", "project"),
    "compute": _row("run script", "project script"),
    "dataset": _row("source"),
    "figrecipe": _row("figure", "", "figure"),
    "live-paper": _row("paper", "project paper"),
    "scholar": _row("citation"),
    "stats": _row("statistic", "table", "statistic"),
    "web": _row("source"),
    "writer": _row("paper", "paper"),
}

#: The tools of the person's own workspace, by the group of their name.
GROUPS = {
    "clew": _row("claim run", "project"),
    "dataset": _row("source", "", "source"),
    "diagram": _row("figure", "", "figure"),
    "figure": _row("figure", "table", "figure file"),
    "io": _row("file", "file", "file"),
    "notebook": _row("script run", "script", "run"),
    "scholar": _row("citation", "", "citation"),
    "session": _row("run script", "script", "run"),
    "stats": _row("statistic", "table", "statistic"),
    "template": _row("project", "", "project"),
    "writer": _row("paper", "project paper", "paper"),
}

#: What a tool does as a person would say it, where its own title is written for
#: a programmer. By operation id, or the name of a figure tool.
PLAIN = {
    "clew.claims.create": "Link a number of the paper to the file it comes from",
    "clew.claims.get": "Where one number of the paper comes from",
    "clew.claims.list": "The numbers of the paper and where they come from",
    "clew.claims.validate": "Check that the numbers of the paper still match the "
    "data and the last run",
    "compute.jobs.cancel": "Stop a running calculation",
    "compute.jobs.create": "Run a Python script or a piece of code",
    "compute.jobs.get": "Is my calculation finished",
    "compute.jobs.list": "The calculations that run or ran",
    "compute.jobs.tail": "What a script printed, and its error",
    "dataset.datasets.list": "Find open data others have published",
    "figrecipe.figures.render": "Draw a figure from numbers in the chat",
    "figrecipe_plt_compose": "Put several figures together as panels A, B, C",
    "figrecipe_plt_plot": "Draw or redraw a figure from a data file: size, font, "
    "colors, error bars",
    "figrecipe_plt_reproduce": "Redraw an existing figure from its recipe",
    "hub.academic-eligibilities.get": "Is there a cheaper plan for my university",
    "hub.credit-entries.list": "Every charge on my account",
    "hub.credits.get": "What I have used and what is left this month",
    "hub.files.copy": "Copy a file",
    "hub.files.create": "Make a new file or folder",
    "hub.files.delete": "Delete a file or folder",
    "hub.files.get": "Open a file and read what is in it",
    "hub.files.list": "What is in a folder of the project",
    "hub.files.move": "Rename or move a file or folder",
    "hub.files.update": "Change the text of a file",
    "hub.prices.list": "What the plans and services cost",
    "hub.projects.create": "Make a new project, a place for a study",
    "hub.projects.export": "Download the whole project",
    "hub.projects.list": "Which projects I have, and when they were changed",
    "hub.reviews.list": "What the reviewers said",
    "hub.review-replies.create": "Answer a reviewer",
    "hub.start-overs.restore": "Bring back what starting over took away",
    "hub.submissions.create": "Publish the paper so that others can read and review it",
    "hub.uploads.create": "Upload a file from my computer",
    "hub.usage-totals.list": "What I spent, and on what",
    "live-paper.citations.list": "Check the references of the paper",
    "live-paper.comments.list": "What readers wrote about the paper",
    "scholar.bibtex-entries.enrich": "Complete the reference list: DOI, abstract",
    "scholar.papers.list": "Find published studies on a question",
    "stats.corrections.run": "Correct for many tests: Holm, Bonferroni, FDR",
    "stats.descriptives.run": "Mean, spread, missing and odd values of a column",
    "stats.power-analyses.run": "How many participants a study needs",
    "stats.tests.recommend": "Which statistical test fits my data",
    "stats.tests.run": "Is a difference or relation real: t-test, ANOVA, "
    "correlation, chi-square",
    "web.searches.create": "Search the internet",
    "web.sources.create": "Read a web page",
    "writer.compiles.create": "Make the PDF of a LaTeX paper",
}

#: Somebody else sees or gets what these make.
SEEN_BY_OTHERS = frozenset(
    {
        "hub.projects.update",
        "hub.review-replies.create",
        "hub.reviews.create",
        "hub.reviews.update",
        "hub.submissions.close",
        "hub.submissions.create",
        "live-paper.comments.create",
    }
)
#: Needs the write permission, and changes nothing of the person's.
CALCULATES = frozenset({"clew.claims.validate", "web.searches.create"})
#: What cannot be taken back, by verb and by operation.
FINAL_VERBS = frozenset({"cancel", "delete", "publish", "rotate", "test"})
FINAL = frozenset(
    {
        "compute.jobs.create",
        "hub.events.create",
        "hub.files.update",
        "hub.review-replies.create",
        "live-paper.comments.create",
        "writer.compiles.create",
    }
)
#: Deleted, and simply made again.
CAN_BE_MADE_AGAIN = frozenset({"hub.push-subscriptions.delete"})


def _cost(operation_id: str, compute_cost: str) -> str:
    from apps.infra.spend_app.credits.config import operation_fee_usd

    if operation_fee_usd(operation_id) > 0:
        return MONEY
    return FREE if compute_cost == "light" else COMPUTE


def _changes(operation_id: str, about: tuple, access: str, project: bool) -> str:
    if access != "write" or operation_id in CALCULATES:
        return NOTHING
    if operation_id in SEEN_BY_OTHERS or operation_id.endswith(".publish"):
        return OTHERS
    return PROJECT if project or "project" in about else ACCOUNT


def of(
    operation_id: str, *, access: str, compute_cost: str, project_scoped: bool
) -> Facts:
    """The facts of one ``scitex.apis`` operation."""
    resource, _, verb = operation_id.rpartition(".")
    package = operation_id.partition(".")[0]
    row = (
        OPERATIONS.get(operation_id) or RESOURCES.get(resource) or PACKAGES.get(package)
    )
    if row is None:
        row = _row("project", "project") if project_scoped else _row("service")
    about, needs, makes = row
    changes = _changes(operation_id, about, access, project_scoped)
    undo = None
    if changes != NOTHING:
        final = verb in FINAL_VERBS or operation_id in FINAL
        undo = not final or operation_id in CAN_BE_MADE_AGAIN
    return Facts(about, needs, makes, changes, _cost(operation_id, compute_cost), undo)


def of_operation(op) -> Facts:
    """:func:`of` an ``ApiOperation``."""
    return of(
        op.operation_id,
        access=op.access,
        compute_cost=op.compute_cost,
        project_scoped=bool(op.project_scoped),
    )


def of_workspace_tool(name: str, *, changes: bool, destructive: bool = False) -> Facts:
    """The facts of a tool that runs in the person's workspace, by its name."""
    group, _, rest = name.partition("_")
    if group in ("plt", "figrecipe"):
        group = "diagram" if rest.startswith("diagram") else "figure"
    about, needs, makes = GROUPS.get(group, _row("project", "project"))
    if not changes:
        return Facts(about, needs, (), NOTHING, COMPUTE)
    return Facts(about, needs, makes, PROJECT, COMPUTE, not destructive)


def undescribed(operation_ids) -> list[str]:
    """Those of *operation_ids* that no row of the tables describes."""
    return [
        name
        for name in operation_ids
        if name not in OPERATIONS and name.rpartition(".")[0] not in RESOURCES
    ]


# EOF
