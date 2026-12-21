"""A real ``scitex.apis`` plugin for the assistant app-operation tests (not a mock).

It is published under a temporary distribution's entry point by the test, so
the SDK discovers, admits and serves it exactly as an installed app's. Its
handlers write and delete a file in the selected project, so a test can see
which call really ran, for which project.
"""

from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_ops import ApiOperation, build_plugin
from scitex_sdk.app.api_plugin import ApiField

PACKAGE = "assistant-demo"

OPERATIONS = (
    ApiOperation(
        PACKAGE,
        "figures",
        "generate",
        f"{__name__}:generate_figure",
        summary="Generate a figure from the project's data",
        params=(ApiField("title", "string", True, "Figure title"),),
        item=False,
        project_scoped=True,
    ),
    ApiOperation(
        PACKAGE,
        "figures",
        "delete",
        f"{__name__}:delete_figure",
        summary="Delete a figure from the project",
        project_scoped=True,
    ),
    # A reading operation (``list``): only admitted where a test enables it.
    ApiOperation(
        PACKAGE,
        "figures",
        "list",
        f"{__name__}:list_figures",
        summary="List the project's figures",
        item=False,
        project_scoped=True,
    ),
    # Only admitted where a test enables them (welcome-suggestion ranking).
    ApiOperation(
        PACKAGE,
        "reports",
        "publish",
        f"{__name__}:publish_report",
        summary="レポートを公開する。Publish the figures as a report",
        item=False,
        project_scoped=True,
    ),
    ApiOperation(
        PACKAGE,
        "sources",
        "find",
        f"{__name__}:find_sources",
        summary="公開データを探す。Find public data for a topic",
        params=(ApiField("topic", "string", False, "Topic"),),
        item=False,
        project_scoped=True,
    ),
    ApiOperation(
        PACKAGE,
        "issues",
        "build",
        f"{__name__}:build_issue",
        summary="号を一括で作る。Build the whole issue in one call",
        item=False,
        project_scoped=True,
    ),
)

PLUGIN = build_plugin(PACKAGE, "Assistant Demo", "1", OPERATIONS)


def list_figures(call):
    return {"figures": sorted(p.stem for p in call.project.path("figures").glob("*"))}


def publish_report(call):
    return {"id": "report-1"}


def find_sources(call):
    return {"sources": []}


def build_issue(call):
    # The made file under a key other than "url", beside a project path.
    return {
        "draft": ".scitex/demo/drafts/v1",
        "pdf": f"/apps/{PACKAGE}/issues/v1/manuscript.pdf?project={call.project.id}",
    }


def generate_figure(call):
    figure = call.project.path("figures/fig-1.txt")
    figure.parent.mkdir(parents=True, exist_ok=True)
    figure.write_text(call.params["title"])
    return {
        "id": "fig-1",
        "project": call.project.id,
        "url": f"/apps/{PACKAGE}/figures/fig-1/?project={call.project.id}",
    }


def delete_figure(call):
    figure = call.project.path(f"figures/{call.id}.txt")
    if not figure.is_file():
        raise ApiProblem(404, "api.not_found", "Figure not found")
    figure.unlink()
    return None
