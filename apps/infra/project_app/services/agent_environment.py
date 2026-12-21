"""Which shared Apptainer image a project was created with.

Every user runs the same shared image (``settings.SINGULARITY_IMAGE_PATH``,
normally the ``current-sandbox`` symlink that
``deployment/singularity/build-scripts/build_sandbox.sh`` points at the newest
``sandbox-YYYYMMDD_HHMMSS/``). A project holds only a settings file, and that
file records the image version at creation, so the environment a user expects
can be compared with the one that is live now.

The record lives in ``<project>/.scitex/agent/tools.yaml`` (``tools.json``
when PyYAML is missing) under the ``container:`` key. Other top-level keys in
that file belong to other features and are kept.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

try:
    import yaml

    HAS_YAML = True
except ImportError:
    HAS_YAML = False

logger = logging.getLogger(__name__)

DEFAULT_IMAGE_PATH = "/app/singularity/current-sandbox"
SITE_PACKAGES_GLOBS = (
    "usr/local/lib/python3*/site-packages",
    "usr/lib/python3*/site-packages",
    "usr/lib/python3*/dist-packages",
)
_VERSION_LINE = re.compile(r"^Version:\s*(\S+)\s*$", re.MULTILINE)


def configured_image_path() -> Path:
    """The shared image path from settings, read at call time."""
    from django.conf import settings

    return Path(getattr(settings, "SINGULARITY_IMAGE_PATH", None) or DEFAULT_IMAGE_PATH)


def _scitex_version(sandbox: Path) -> str:
    """The scitex version installed in a sandbox directory, or "" if not found."""
    for pattern in SITE_PACKAGES_GLOBS:
        for site_packages in sorted(sandbox.glob(pattern)):
            for metadata in sorted(site_packages.glob("scitex-*.dist-info/METADATA")):
                try:
                    match = _VERSION_LINE.search(metadata.read_text(errors="replace"))
                except OSError:
                    continue
                if match:
                    return match.group(1)
    return ""


def current_image(path: Optional[Path] = None) -> dict:
    """Describe the shared image without running it.

    Returns ``{"image", "version", "scitex"}``. ``version`` is the name of the
    resolved sandbox directory (or the ``.sif`` file name without suffix).
    Never raises because the image is missing: what is not knowable is "".
    """
    image = Path(path) if path is not None else configured_image_path()
    info = {"image": str(image), "version": "", "scitex": ""}
    try:
        if image.suffix == ".sif":
            info["version"] = image.resolve().stem if image.exists() else image.stem
            return info
        if not image.exists():
            return info
        resolved = image.resolve()
        info["version"] = resolved.name
        if resolved.is_dir():
            info["scitex"] = _scitex_version(resolved)
    except OSError as exc:
        logger.warning("Could not inspect the shared image %s: %s", image, exc)
    return info


def _record_file(project_path: Path) -> Path:
    name = "tools.yaml" if HAS_YAML else "tools.json"
    return Path(project_path) / ".scitex" / "agent" / name


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text()
    data = yaml.safe_load(text) if HAS_YAML else json.loads(text or "{}")
    return data if isinstance(data, dict) else {}


def record_environment(project_path: Path, *, image: Optional[dict] = None) -> Path:
    """Write the creation-time ``container:`` snapshot into the project.

    An existing ``container:`` block is kept as it is: the snapshot belongs to
    the moment of creation. Other top-level keys are preserved.
    """
    target = _record_file(project_path)
    data = _load(target)
    if data.get("container"):
        return target
    info = image if image is not None else current_image()
    data["container"] = {
        "image": info.get("image", ""),
        "version": info.get("version", ""),
        "scitex": info.get("scitex", ""),
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    if HAS_YAML:
        target.write_text(
            yaml.safe_dump(data, default_flow_style=False, sort_keys=False)
        )
    else:
        target.write_text(json.dumps(data, indent=2) + "\n")
    return target


def _record_files(project_path: Path) -> tuple[Path, ...]:
    agent_dir = Path(project_path) / ".scitex" / "agent"
    yaml_file, json_file = agent_dir / "tools.yaml", agent_dir / "tools.json"
    return (yaml_file, json_file) if HAS_YAML else (json_file,)


def recorded_image(project_path: Path) -> Optional[dict]:
    """The ``container:`` block the project was created with, or ``None``.

    Reads ``tools.yaml`` (then ``tools.json``). A missing file, a missing or
    malformed block, or a file that cannot be read or parsed gives ``None``.
    """
    for path in _record_files(project_path):
        try:
            if not path.is_file():
                continue
            text = path.read_text()
            data = yaml.safe_load(text) if path.suffix == ".yaml" else json.loads(text)
        except Exception as exc:  # Unreadable or unparsable: no usable record.
            logger.warning("Could not read the agent environment %s: %s", path, exc)
            return None
        container = data.get("container") if isinstance(data, dict) else None
        return dict(container) if isinstance(container, dict) else None
    return None


def _labelled(version: str, scitex: str) -> str:
    return f"{version} (scitex {scitex})" if scitex else version


def environment_note(project_path: Path, *, now: Optional[dict] = None) -> str:
    """One line for the AI's system text: the project's image against the live one.

    *now* is the shared image as ``current_image()`` describes it (the
    default). ``""`` when the project has no usable record. Never raises.
    """
    try:
        record = recorded_image(project_path)
        old = str((record or {}).get("version") or "")
        if not old:
            return ""
        old_scitex = str(record.get("scitex") or "")
        live = now if now is not None else current_image()
        new = str(live.get("version") or "")
        new_scitex = str(live.get("scitex") or "")
        if new == old:
            return (
                "Project environment: shared Apptainer image "
                f"{_labelled(old, old_scitex or new_scitex)}, the current one."
            )
        if not new:
            return (
                "Project environment: this project was made with Apptainer image "
                f"{_labelled(old, old_scitex)}."
            )
        return (
            "Project environment: this project was made with Apptainer image "
            f"{_labelled(old, old_scitex)}; the shared image is now "
            f"{_labelled(new, new_scitex)}. Mention this if the user's results "
            "may depend on versions."
        )
    except Exception as exc:  # The note is optional context for the prompt.
        logger.warning("Could not describe the agent environment: %s", exc)
        return ""


def try_record_environment(project_path: Path, *, image: Optional[dict] = None):
    """``record_environment`` for creation paths: logs a failure, never raises."""
    try:
        return record_environment(project_path, image=image)
    except Exception as exc:  # A missing record must never fail a creation.
        logger.error(
            "Could not record the agent environment in %s: %s", project_path, exc
        )
        return None
