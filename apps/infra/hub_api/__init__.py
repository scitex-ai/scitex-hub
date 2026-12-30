"""The ``hub`` dock: Hub-native platform resources at /api/v1/hub/.

API contract v1 (scitex-sdk ``docs/design/api-contract-v1.md`` §0, §3.7):
the Hub declares its own platform resources as an ordinary plugin with
package slug ``hub``, built by the SDK's operation layer and served by the
same generic machinery as every leaf. There is no second grammar: URL,
method, status, scope (``hub:<resource>:<read|write>``), MCP tool name
(``hub_<resource>_<verb>``), OpenAPI operationId, problem+json errors,
pagination, ``X-Request-Id`` and idempotency are all derived.

The plugin lives in Hub source and is mounted by an explicit ref
(:data:`HUB_REF`) from ``config/urls.py``, not by entry-point discovery.

``PLUGIN`` and ``OPERATIONS`` are built when asked for, not on import:
``hub.files.grade`` names the host's levels, which are set at start-up.
"""

from __future__ import annotations

from functools import lru_cache

from scitex_sdk.app.api_ops import build_plugin
from scitex_sdk.app.api_plugin import ApiPluginRef

from . import (
    _academic_eligibility,
    _artifact_openers,
    _assistant_confirmations,
    _assistant_settings,
    _assistant_usage,
    _capabilities,
    _changes,
    _credits,
    _docks,
    _events,
    _export,
    _files,
    _image_versions,
    _password_rules,
    _passwords,
    _project_rename,
    _project_reset,
    _projects,
    _push_subscriptions,
    _reviews,
    _spend_caps,
    _start_over,
    _submissions,
    _tokens,
    _uploads,
    _users,
)

_BEFORE_FILES = (
    *_users.OPERATIONS,
    *_tokens.OPERATIONS,
    *_credits.OPERATIONS,
    *_academic_eligibility.OPERATIONS,
    *_spend_caps.OPERATIONS,
    *_projects.OPERATIONS,
    *_project_rename.OPERATIONS,
    *_project_reset.OPERATIONS,
    *_start_over.OPERATIONS,
)
_AFTER_FILES = (
    *_image_versions.OPERATIONS,
    *_artifact_openers.OPERATIONS,
    *_uploads.OPERATIONS,
    *_events.OPERATIONS,
    *_docks.OPERATIONS,
    *_changes.OPERATIONS,
    *_export.OPERATIONS,
    *_password_rules.OPERATIONS,
    *_passwords.OPERATIONS,
    *_capabilities.OPERATIONS,
    *_submissions.OPERATIONS,
    *_reviews.OPERATIONS,
    *_push_subscriptions.OPERATIONS,
    *_assistant_usage.OPERATIONS,
    *_assistant_confirmations.OPERATIONS,
    *_assistant_settings.OPERATIONS,
)


@lru_cache(maxsize=1)
def _built(_grade_choices):
    """``(plugin, operations)`` for the host's levels."""
    operations = (*_BEFORE_FILES, *_files.operations(), *_AFTER_FILES)
    return build_plugin("hub", "SciTeX Hub platform API", "1", operations), operations


def __getattr__(name: str):
    if name in ("PLUGIN", "OPERATIONS"):
        return _built(_files.grade_choices())[name == "OPERATIONS"]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


HUB_REF = ApiPluginRef(
    name="hub", target=f"{__name__}:PLUGIN", distribution="scitex-hub"
)

__all__ = ["HUB_REF", "OPERATIONS", "PLUGIN"]
