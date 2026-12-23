"""A real ``scitex.apis`` plugin that declares what it makes in a project.

Published under a temporary distribution's entry point by the test, so the SDK
discovers and admits it like an installed app.
"""

from scitex_sdk.app.api_ops import ApiOperation, build_plugin
from scitex_sdk.made import Made

PACKAGE = "maker-demo"


def keep_scans(project_root, path):
    """A run with scanned forms stays; a run nobody can read raises."""
    run = project_root / path
    if (run / "broken.json").exists():
        raise ValueError("this run's record is damaged")
    return "It holds the only copy of the forms." if (run / "scans").is_dir() else None


def count_articles(call):
    return {"articles": 0}


PLUGIN = build_plugin(
    PACKAGE,
    "Maker Demo",
    "1",
    (
        ApiOperation(
            PACKAGE,
            "articles",
            "count",
            f"{__name__}:count_articles",
            summary="Count the project's articles",
            item=False,
            project_scoped=True,
        ),
    ),
    made=[
        Made(".scitex/maker/articles", "Articles", edited=True),
        Made(".scitex/maker/runs/*", "Runs", keep=keep_scans),
        Made(".scitex/maker/published", "Published articles", published=True),
        Made("report", "Report"),
        Made("issues/*/*/*", "Versions"),
        Made("summary.md", "Summary"),
    ],
)
