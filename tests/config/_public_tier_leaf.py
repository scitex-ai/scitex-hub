"""A stand-in leaf for the hub's public-tier tests, served by the real SDK path.

``probe.sums.run`` is a public_eligible light read; ``probe.renders.create`` a
public_eligible standard write that the tier opens to keys only;
``probe.jobs.run`` a member-only standard action (needs credit).
"""

from scitex_sdk.app.api_ops import ApiOperation, build_plugin
from scitex_sdk.app.api_plugin import ApiField, ApiPluginRef
from scitex_sdk.app.api_serve import api_urlpatterns

VALUES = ApiField("values", "array", True, "Numbers")
OPERATIONS = (
    ApiOperation(
        "probe",
        "sums",
        "run",
        f"{__name__}:run_sum",
        summary="Add numbers",
        item=False,
        read_only=True,
        params=(VALUES,),
        exposure="public_eligible",
    ),
    ApiOperation(
        "probe",
        "renders",
        "create",
        f"{__name__}:create_render",
        summary="Render",
        params=(VALUES,),
        exposure="public_eligible",
        compute_cost="standard",
    ),
    ApiOperation(
        "probe",
        "batches",
        "run",
        f"{__name__}:run_batch",
        summary="A metered member computation",
        item=False,
        params=(VALUES,),
        compute_cost="standard",
    ),
)
PLUGIN = build_plugin("probe", "Probe API", "1", OPERATIONS)


def run_sum(call):
    return {"total": sum(call.params["values"]), "class": call.priority_class}


def create_render(call):
    return {"id": "r1", "class": call.priority_class}


def run_batch(call):
    return {"total": sum(call.params["values"]), "class": call.priority_class}


TIER = {
    "probe.sums.run": {"public": True, "limits": "light"},
    "probe.renders.create": {"public": True, "limits": "light", "requires": "key"},
}
REF = ApiPluginRef(name="probe", target=f"{__name__}:PLUGIN", distribution="")


def _urlpatterns():
    # The probe (REST, and hosted MCP at /api/v1/mcp-probe with anonymous
    # sessions on, as the hub's /api/v1/mcp runs) first, then the hub's own
    # URLconf, so hub links (Billing, for the 402 top-up link) still reverse.
    from scitex_sdk.app.api_mcp_http import HostedMcp, mcp_urlpattern

    from config.urls import urlpatterns as hub

    probe_mcp = mcp_urlpattern(
        "api/v1/mcp-probe", endpoint=HostedMcp([PLUGIN], anonymous=True)
    )
    return [probe_mcp] + api_urlpatterns([REF], catch_all=False) + list(hub)


urlpatterns = _urlpatterns()
