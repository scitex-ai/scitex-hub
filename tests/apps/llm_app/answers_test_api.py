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
    # Only admitted where a test enables it (values an answer may repeat).
    ApiOperation(
        PACKAGE,
        "surveys",
        "ratios",
        f"{__name__}:read_ratios",
        summary="Read the monthly ratios",
        item=False,
        project_scoped=True,
        read_only=True,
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


def read_ratios(call):
    return {"rows": [["2026年8月", 1.07], ["2026年9月", 1.09]]}
