"""A stand-in leaf with two read operations, for the Hub's operation allowlist tests.

Installed for real by the tests (a ``scitex-gate`` ``.dist-info`` on
``sys.path``), so it is discovered like any pip-installed SciTeX leaf and is
covered by the Hub's ``scitex-*`` trusted pattern. Only the allowlist decides
whether ``gate.papers.list`` / ``gate.drafts.list`` are served.
"""

from scitex_sdk.app.api_exec import ApiPage
from scitex_sdk.app.api_ops import ApiOperation, build_plugin

OPERATIONS = (
    ApiOperation("gate", "papers", "list", f"{__name__}:list_papers", paginated=True),
    ApiOperation("gate", "drafts", "list", f"{__name__}:list_drafts", paginated=True),
)
PLUGIN = build_plugin("gate", "Gate API", "1", OPERATIONS)


def list_papers(call):
    return ApiPage([{"id": "p1"}], has_more=False, total=1)


def list_drafts(call):
    return ApiPage([{"id": "d1"}], has_more=False, total=1)
