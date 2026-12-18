"""Installed Hub identity shared by template adapters and runtime checks."""

import re
from importlib.metadata import PackageNotFoundError, metadata

_RELEASE_SERIES = re.compile(r"^(\d+)\.(\d+)")


def public_version(version: str) -> str:
    """The user-facing release series of a PEP 440 version: ``0.22.0a8`` -> ``0.22``.

    The release stage (alpha/beta/stable) is a product setting
    (config.release_stage), not the package's pre-release segment, so visible
    labels show only MAJOR.MINOR beside the stage word. The exact build stays
    in the footer, tooltips and data attributes for support.
    """
    match = _RELEASE_SERIES.match(version or "")
    return f"{match.group(1)}.{match.group(2)}" if match else version


def get_hub_package_metadata() -> dict[str, str]:
    """Read the wheel/editable distribution, without guessing from checkout files."""
    try:
        installed = metadata("scitex-hub")
    except PackageNotFoundError:
        return {
            "name": "scitex-hub",
            "version": "unknown",
            "public_version": "unknown",
            "description": "",
        }
    version = installed.get("Version", "unknown")
    return {
        "name": installed.get("Name", "scitex-hub"),
        "version": version,
        "public_version": public_version(version),
        "description": installed.get("Summary", ""),
    }
