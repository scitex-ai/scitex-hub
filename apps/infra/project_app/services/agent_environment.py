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
versions (``SCITEX_HUB_IMAGE_VERSIONS_DIR``); the current image only for a
project without a record. A recorded version that is no longer kept is a
failure (``user_workspace.WorkspaceUnavailable``), never a silent run on
another image (operator ruling 2026-12-22, uid 3403: "no odd fallbacks").
Its ``id`` is the readable name shown wherever a run is reported
(:func:`image_id`, :func:`image_label`); the shared link's name is never
one, its target decides. :func:`choose_image_version` switches a project to
another kept version (:func:`kept_versions`). Where a compute node has an
image: ``console_app.services.workspace_image``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import stat
import tempfile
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
#: Names of links that move from version to version (``current-sandbox``).
_MOVING = "current"
_YAML_ERRORS = (yaml.YAMLError,) if HAS_YAML else ()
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
    resolved sandbox directory (or the ``.sif`` file name without suffix),
    also when the shared link names a path that only the compute nodes have.
    Never raises because the image is missing: what is not knowable is "".
    """
    image = Path(path) if path is not None else configured_image_path()
    info = {"image": str(image), "version": "", "scitex": ""}
    try:
        if image.suffix != ".sif" and not (image.exists() or image.is_symlink()):
            return info
        resolved = image.resolve()
        info["version"] = version_name(resolved)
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
    Path(project_path).mkdir(parents=True, exist_ok=True)
    target = _owned_record(project_path)
    data = _load(target)
    if data.get("container"):
        return target
    info = image if image is not None else current_image()
    data["container"] = _block(info)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_dump(data))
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


def version_name(image) -> str:
    """:func:`image_id`, or "" for a name that moves (``current-sandbox``):
    it says nothing about which version it is."""
    name = image_id(image)
    return "" if name.startswith(_MOVING) else name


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


def _is_version(path: Path) -> bool:
    """Whether *path* is a kept image: a ``.sif`` file or a sandbox folder,
    not a link and not another folder beside them."""
    if path.is_symlink() or path.name.startswith((".", _MOVING)):
        return False
    if path.suffix == ".sif":
        return path.is_file()
    return path.is_dir() and (
        path.name.startswith("sandbox-") or (path / ".singularity.d").is_dir()
    )


def kept_versions(root: Optional[Path] = None) -> list[Path]:
    """The kept official images under *root* (:func:`image_versions_dir`),
    newest name first. Empty when this process cannot see the folder."""
    root = Path(root) if root is not None else image_versions_dir()
    try:
        found = [path for path in root.iterdir() if _is_version(path)]
    except OSError as exc:
        logger.info("Image versions not readable in %s: %s", root, exc)
        return []
    return sorted(found, key=image_id, reverse=True)


def shared_image() -> Path:
    """The image the shared link points at: the kept version of that name, else
    the link's target as it is (a server that keeps no versions, or cannot
    see them)."""
    configured = configured_image_path()
    version = current_image(configured)["version"]
    return find_image_version(version) or configured.resolve()


def find_image_version(version: str, root: Optional[Path] = None) -> Optional[Path]:
    """The kept image of *version* under *root*: ``<version>/`` or ``<version>.sif``.

    ``None`` for no such image, and for a *version* that is not a plain name
    (a record must not point the run outside the versions folder).
    """
    if not version or version in {".", ".."} or "/" in version or "\\" in version:
        return None
    root = Path(root) if root is not None else image_versions_dir()
    folder, sif = root / version, root / f"{version}.sif"
    return next((path for path in (folder, sif) if _is_version(path)), None)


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
    * ``current``: the project has no record, or an empty version (made
      while the Hub could not see the images); the shared image.

    Raises ``user_workspace.WorkspaceUnavailable`` when the recorded version
    is gone from disk: the project runs on its version or not at all.
    """
    if username:
        override = _user_override(username)
        if override:
            path = Path(override)
            return _image(image_id(path), path, _scitex_of(path), "user")
    configured = configured_image_path()
    live = current_image(configured)
    record = recorded_image(Path(project_path)) if project_path else None
    version = version_name(str((record or {}).get("version") or ""))
    if not version:
        return _image(live["version"], configured, live["scitex"], "current")
    found = find_image_version(version)
    if found is None and version == live["version"]:
        found = configured.resolve()
    if found is None:
        raise _version_gone(version)
    scitex = _scitex_of(found, str(record.get("scitex") or ""))
    return _image(version, found, scitex, "pinned")


def _version_gone(version: str):
    """The failure of a project whose recorded image version is not kept."""
    from django.utils.translation import gettext as _

    from apps.workspace.console_app.services.user_workspace import (
        WorkspaceUnavailable,
    )

    return WorkspaceUnavailable(
        _("%(id)s is no longer kept; choose another version.") % {"id": version},
        _("Choose it in the project's Settings, under Environment."),
    )


# --- switching a project's version ------------------------------------------


class ImageVersionRefused(ValueError):
    """A project's image version could not be changed. ``code`` says why:
    ``not_kept``, or ``record`` (the project's record cannot be written)."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


def _unwritable() -> ImageVersionRefused:
    from django.utils.translation import gettext as _

    return ImageVersionRefused(
        "record", _("The project's .scitex/agent/tools.yaml cannot be written.")
    )


def _owned_record(project_path: Path) -> Path:
    """The record's path inside the project. The folder is its users' to
    change, so a link that leads out of the project is refused."""
    from .filesystem.permissions import resolve_repository_path

    root = Path(project_path)
    relative = _record_file(root).relative_to(root).as_posix()
    target = resolve_repository_path(root, relative)
    if target is None or not root.is_dir():
        raise _unwritable()
    return target


def choose_image_version(project_path, version: str) -> dict:
    """Pin the project to kept *version*; the new ``container:`` block.

    Other top-level keys are preserved. Raises :class:`ImageVersionRefused`
    for a version that is not kept: the choice is an ID, never a path.
    """
    from django.utils.translation import gettext as _

    found = find_image_version(version)
    if found is None:
        raise ImageVersionRefused(
            "not_kept",
            _("%(id)s is no longer kept; choose another version.") % {"id": version},
        )
    target = _owned_record(project_path)
    try:
        data = _load(target)
        data["container"] = _block(
            {"image": str(found), "version": image_id(found), "scitex": _scitex_of(found)}
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        _replace(target, _dump(data))
    except (OSError, ValueError, *_YAML_ERRORS) as exc:
        logger.error("Image version of %s not recorded: %s", project_path, exc)
        raise _unwritable() from exc
    return data["container"]


def _block(info: dict) -> dict:
    """The ``container:`` block of an image, recorded now."""
    return {
        "image": info.get("image", ""),
        "version": info.get("version", ""),
        "scitex": info.get("scitex", ""),
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def _dump(data: dict) -> str:
    if HAS_YAML:
        return yaml.safe_dump(data, default_flow_style=False, sort_keys=False)
    return json.dumps(data, indent=2) + "\n"


def _replace(target: Path, text: str) -> None:
    """*target* with *text*, whole or not at all.

    An existing file keeps its owner, group and mode: the Workspace's compute
    account may own it, and must still be able to edit it. A new one is for
    the owner and the group only; in a migrated data folder that group is the
    compute account's (setgid folders, ``user_data_access``)."""
    old = target.stat() if target.exists() else None
    fd, temp = tempfile.mkstemp(dir=target.parent, prefix=".write-")
    try:
        with os.fdopen(fd, "w") as out:
            out.write(text)
            new = os.fstat(out.fileno())
            if old is None:
                os.fchmod(out.fileno(), 0o660)
            else:
                if (old.st_uid, old.st_gid) != (new.st_uid, new.st_gid):
                    os.fchown(out.fileno(), old.st_uid, old.st_gid)
                os.fchmod(out.fileno(), stat.S_IMODE(old.st_mode) & 0o777)
        os.replace(temp, target)
    except BaseException:
        os.unlink(temp)
        raise


def version_choices(project_path) -> list[dict]:
    """``[{"id", "current", "selected"}]``: the kept versions, newest first.

    ``current``: the shared image's version; ``selected``: the project's
    recorded one (none for a project without a version).
    """
    current = current_image()["version"]
    record = recorded_image(Path(project_path)) if project_path else None
    mine = str((record or {}).get("version") or "")
    return [
        {"id": id_, "current": id_ == current, "selected": id_ == mine}
        for id_ in map(image_id, kept_versions())
    ]


def _image(id_: str, path: Path, scitex: str, source: str) -> dict:
    return {
        "id": id_,
        "path": str(path),
        "scitex": scitex,
        "pinned": source == "pinned",
        "source": source,
    }


def run_note(project_path, *, username: str = "") -> str:
    """The one sentence of the AI's system text about the project's image.

    The image the project's tools run on (:func:`project_image`), or why
    they cannot run (its recorded version is no longer kept). ``""`` when it
    cannot be told. Never raises.
    """
    from apps.workspace.console_app.services.user_workspace import (
        WorkspaceUnavailable,
    )

    try:
        image = project_image(project_path, username=username)
        return (
            f"SciTeX tools of this project run on Apptainer image {image_label(image)}."
        )
    except WorkspaceUnavailable as exc:
        return f"SciTeX tools of this project cannot run: Apptainer image {exc.message}"
    except Exception as exc:  # The note is optional context for the prompt.
        logger.warning("Could not tell the project's image: %s", exc)
        return ""
