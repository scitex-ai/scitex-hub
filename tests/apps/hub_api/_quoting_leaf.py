"""A stand-in claim check whose answer quotes absolute places a run recorded.

Its package has the name of a real one (``clew``), so the host's rule for that
package's answers applies to it. Nothing registers it; a test mounts it.
"""

from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_ops import ApiOperation, build_plugin
from scitex_sdk.app.api_plugin import ApiError, ApiField

#: Parts of the places below that must not be in an answer.
OUTSIDE = ("someone", "other-study", "srv", "file:")
DETAILS = [
    "Source file hash matches",
    "environment: tool==1.0 not_from_index: installed from local archive "
    "(file:///home/someone/other-study/dist/tool-1.0-py3-none-any.whl), not a "
    "package index",
    "1 external input(s) missing on this machine: "
    "['/srv/users/someone/other study/table.csv']",
    "Source file missing: /srv/users/someone/other-study/table.csv",
    "value[value]: pointer '/test/auc': no key 'auc'",
    "see https://example.org/docs/claims for the rules, 5 mg/kg/day",
]

OPERATIONS = (
    ApiOperation(
        "clew",
        "claims",
        "validate",
        f"{__name__}:validate",
        item=False,
        params=(
            ApiField("fail", "boolean", False),
            ApiField("crash", "boolean", False),
        ),
        read_only=True,
        errors=(ApiError("clew.path_outside_project", 422, "Outside"),),
    ),
)
PLUGIN = build_plugin("clew", "Claim API", "1", OPERATIONS)


def validate(call):
    if call.params.get("crash"):
        raise RuntimeError("the worker is gone")
    if call.params.get("fail"):
        raise ApiProblem(422, "clew.path_outside_project", DETAILS[3])
    return {
        "claims": [
            {
                "claim_id": "auc",
                "location": "paper/main.tex:L3",
                "source_keys": {".": {"pointer": "/test/auc"}},
                "details": DETAILS,
            }
        ]
    }
