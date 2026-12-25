"""A stand-in operation that is paid for, and can end in each way a call can end.

Nothing registers it; a test mounts it with the SDK's own view.
"""

from scitex_sdk.app.api_exec import ApiProblem
from scitex_sdk.app.api_ops import ApiOperation, build_plugin
from scitex_sdk.app.api_plugin import ApiError, ApiField

OPERATION = "clew.claims.validate"
OPERATIONS = (
    ApiOperation(
        "clew",
        "claims",
        "validate",
        f"{__name__}:validate",
        item=False,
        params=(ApiField("end", "string", False),),
        read_only=True,
        errors=(ApiError("clew.path_outside_project", 422, "Outside"),),
    ),
)
PLUGIN = build_plugin("clew", "Claim API", "1", OPERATIONS)


def validate(call):
    end = call.params.get("end")
    if end == "crash":
        raise RuntimeError("the worker is gone")
    if end == "off":
        raise ApiProblem(503, "clew.unavailable", "the service is off")
    # Read as a compute job, this answer cannot be finished: "odd" is no job's id.
    return {"id": "odd", "state": "failed"}
