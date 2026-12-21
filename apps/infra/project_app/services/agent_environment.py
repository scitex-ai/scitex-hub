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

Operator, 2026-12-22: every official image version is kept, never
overwritten, and a project RUNS on the version recorded at its creation
(fixed, but switchable). :func:`project_image` is the one answer to "which
image does this project run on": the recorded version found among the kept
versions (``SCITEX_HUB_IMAGE_VERSIONS_DIR``), else the current image. Its
``id`` is the readable name shown wherever a run is reported
(:func:`image_id`, :func:`image_label`).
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
            info["version"] = image_id(image.resolve() if image.exists() else image)
            return info
        if not image.exists():
            return info
        resolved = image.resolve()
        info["version"] = image_id(resolved)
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


# --- which image a project runs on -----------------------------------------


def image_id(image) -> str:
    """The readable ID of an image: its version name.

    The kept folder's name (``sandbox-20261222_101500``), or a ``.sif``
    file's name without the suffix. The ONE place the ID is derived, so a
    new naming scheme for the official images changes only this.
    """
    path = Path(str(image))
    return path.stem if path.suffix == ".sif" else path.name


def image_label(image: dict) -> str:
    """``sandbox-20261222_101500 (pinned)``: the ID and where it came from."""
    return f"{image.get('id') or 'unversioned'} ({image.get('source') or 'current'})"


def image_versions_dir() -> Path:
    """Where the kept official image versions are.

    ``settings.SCITEX_HUB_IMAGE_VERSIONS_DIR``; empty: the folder the shared
    image resolves into, so the siblings of ``current-sandbox``'s target
    count.
    """
    from django.conf import settings

    configured = getattr(settings, "SCITEX_HUB_IMAGE_VERSIONS_DIR", "")
    if configured:
        return Path(configured)
    return configured_image_path().resolve().parent


def find_image_version(version: str, root: Optional[Path] = None) -> Optional[Path]:
    """The kept image of *version* under *root*: ``<version>/`` or ``<version>.sif``.

    ``None`` for no such image, and for a *version* that is not a plain name
    (a record must not point the run outside the versions folder).
    """
    if not version or version in {".", ".."} or "/" in version or "\\" in version:
        return None
    root = Path(root) if root is not None else image_versions_dir()
    folder, sif = root / version, root / f"{version}.sif"
    if folder.is_dir():
        return folder
    if sif.is_file():
        return sif
    return None


def _user_override(username: str) -> str:
    from apps.workspace.console_app.services.apptainer_runner import (
        user_container_override,
    )

    return user_container_override(username)


def _scitex_of(path: Path, fallback: str = "") -> str:
    return (_scitex_version(path) if path.is_dir() else "") or fallback


def project_image(project_path, *, username: str = "") -> dict:
    """The image a project's SciTeX tools run on.

    Returns ``{"id", "path", "scitex", "pinned", "source"}``. In order:

    * ``user``: the user's own container (``UserProfile.apptainer_container_path``).
    * ``pinned``: the version recorded at creation, found among the kept
      versions (:func:`find_image_version`); the current image when it IS
      that version.
    * ``current``: the project has no record; the shared image.
    * ``fallback``: the recorded version is gone from disk; the shared image,
      with a warning in the log (``recorded`` names the missing version).
    """
    if username:
        override = _user_override(username)
        if override:
            path = Path(override)
            return _image(image_id(path), path, _scitex_of(path), "user")
    configured = configured_image_path()
    live = current_image(configured)
    current_id = live["version"] or image_id(configured)
    record = recorded_image(Path(project_path)) if project_path else None
    version = str((record or {}).get("version") or "")
    if not version:
        return _image(current_id, configured, live["scitex"], "current")
    found = find_image_version(version)
    if found is None and version == live["version"]:
        found = configured.resolve()
    if found is not None:
        scitex = _scitex_of(found, str(record.get("scitex") or ""))
        return _image(version, found, scitex, "pinned")
    logger.warning(
        "Project %s was made with image %s, which is not in %s; running on %s.",
        project_path,
        version,
        image_versions_dir(),
        current_id,
    )
    fallback = _image(current_id, configured, live["scitex"], "fallback")
    fallback["recorded"] = version
    return fallback


def _image(id_: str, path: Path, scitex: str, source: str) -> dict:
    return {
        "id": id_,
        "path": str(path),
        "scitex": scitex,
        "pinned": source == "pinned",
        "source": source,
    }


def run_note(project_path, *, username: str = "") -> str:
    """One line for the AI's system text: the image the project's tools run on.

    ``""`` when it cannot be told. Never raises.
    """
    try:
        image = project_image(project_path, username=username)
        return (
            f"SciTeX tools of this project run on Apptainer image {image_label(image)}."
        )
    except Exception as exc:  # The note is optional context for the prompt.
        logger.warning("Could not tell the project's image: %s", exc)
        return ""
