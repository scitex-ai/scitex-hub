"""A real ``scitex.apis`` plugin that declares where it keeps people's answers.

Published under a temporary distribution's entry point by the test (as
``assistant_test_api``), so the SDK discovers and admits it like an installed app.
"""

from scitex_sdk.app.api_ops import ApiOperation, build_plugin
from scitex_sdk.grades import Place

PACKAGE = "answers-demo"

OPERATIONS = (
    ApiOperation(
        PACKAGE,
        "surveys",
        "count",
        f"{__name__}:count_surveys",
        summary="Count the project's surveys",
        item=False,
        project_scoped=True,
    ),
)

PLUGIN = build_plugin(
    PACKAGE,
    "Answers Demo",
    "1",
    OPERATIONS,
    places=[Place("data/surveys", "confidential")],
)


def count_surveys(call):
    return {"surveys": 0}
