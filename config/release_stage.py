"""The Hub's release stage: ONE setting drives every stage label.

``settings.SCITEX_HUB_RELEASE_STAGE`` (env ``SCITEX_HUB_RELEASE_STAGE``) is the
single source. The global header badge, the landing hero banner and the About
page notice all read their copy from :func:`get_release_stage`; no template
spells a stage word itself (tests/config/test_release_stage.py enforces it).

The package version is the installed distribution's PEP 440 version, set by
the release process, not by this setting. Its pre-release segment (``a8`` in
``0.22.0a8``) is a build detail, so visible labels show only the release
series (``v0.22``, config.package_metadata.public_version) beside this stage;
the exact build stays in the footer, tooltips and data attributes.

Importable while settings compose: Django is imported inside the functions
only, never at module scope (settings_shared.py calls :func:`normalize_stage`).
"""

from __future__ import annotations

STAGES = ("alpha", "beta", "stable")
DEFAULT_STAGE = "beta"
ENV_VAR = "SCITEX_HUB_RELEASE_STAGE"


def normalize_stage(value: str | None) -> str:
    """Return a known stage; empty means the default, anything else is refused."""
    stage = (value or "").strip().lower() or DEFAULT_STAGE
    if stage not in STAGES:
        raise ValueError(f"{ENV_VAR}={value!r}: expected one of {', '.join(STAGES)}")
    return stage


def _copy(stage: str) -> dict:
    from django.utils.translation import gettext_lazy as _

    if stage == "alpha":
        return {
            "label": _("Alpha"),
            "header_line": _("Alpha — Features may change. Keep backups."),
            "header_aria": _(
                "SciTeX® Cloud is in alpha. Features may change. "
                "Keep separate backups of important work."
            ),
            "banner_title": _("SciTeX® Cloud is in alpha."),
            "about_notice": _(
                "Alpha Release: Active development. Expect breaking changes."
            ),
            "about_status": _(
                "Alpha. Core workflow is functional, but the verification "
                "pipeline is still in development. Expect breaking changes."
            ),
        }
    if stage == "beta":
        return {
            "label": _("Beta"),
            "header_line": _("Beta — Features may change. Keep backups."),
            "header_aria": _(
                "SciTeX® Cloud is in beta. Features may change. "
                "Keep separate backups of important work."
            ),
            "banner_title": _("SciTeX® Cloud is in beta."),
            "about_notice": _("Beta Release: Active development. Features may change."),
            "about_status": _(
                "Beta. Core workflow is functional, and the verification "
                "pipeline is still being extended. Features may change."
            ),
        }
    return {
        "label": None,
        "header_line": None,
        "header_aria": None,
        "banner_title": None,
        "about_notice": None,
        "about_status": None,
    }


def get_release_stage() -> dict:
    """The current stage and its translated copy, for templates and views."""
    from django.conf import settings

    stage = normalize_stage(getattr(settings, ENV_VAR, None))
    return {"stage": stage, "is_pre_release": stage != "stable", **_copy(stage)}
