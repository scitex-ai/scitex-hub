"""The image a SciTeX Workspace starts on, as the compute node sees it.

Operator policy (2026-12-22): every official image version is kept, a project
runs on its own version, and nothing falls back to another image.
``agent_environment.project_image`` says which image a project needs, as a
path of this process (the Hub's view). A Workspace is started by SLURM on a
compute node, which may see the same folder elsewhere; this module maps
between the two and is the broker's check of what may be started:

===========================  ======================================  =============================
what                         the Hub's view                          the compute nodes' view
===========================  ======================================  =============================
the shared image (a link)    ``SINGULARITY_IMAGE_PATH``              ``SCITEX_HUB_SLURM_CONTAINER_PATH``
the kept versions' folder    ``SCITEX_HUB_IMAGE_VERSIONS_DIR``       ``SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR``
a user's own container       in ``USER_DATA_ROOT/<user>``            in ``SCITEX_HUB_SLURM_USER_DATA_ROOT/<user>``
===========================  ======================================  =============================

Without the nodes' folder of versions (and without the same path on both
sides) only the shared image can be started, by its link; a project on
another version fails, saying so. With it the shared image too is started by
its version's own path, so what runs is what is recorded even if the link
moves meanwhile.

The broker never runs a path because a message names it: :func:`admit` looks
the path up among what this server offers and answers with its own values.
"""

from __future__ import annotations

import dataclasses
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class ImageRefused(Exception):
    """The broker was asked to start an image this server does not offer."""


@dataclasses.dataclass(frozen=True)
class Admitted:
    """An image the broker may start."""

    #: Its path on the compute node (what apptainer is given).
    node: str
    #: Its path here (what the launch record keeps).
    hub: str


def _shared_node_path() -> str:
    from apps.workspace.console_app.views.terminal.config import SLURM_CONTAINER_PATH

    return SLURM_CONTAINER_PATH


def _same_view() -> bool:
    """Whether the Hub and the nodes have the shared image at one path."""
    from apps.infra.project_app.services.agent_environment import (
        configured_image_path,
    )

    return str(configured_image_path()) == _shared_node_path()


def node_versions_dir() -> Optional[Path]:
    """The kept versions' folder on the compute nodes; ``None`` when unknown."""
    from django.conf import settings

    from apps.infra.project_app.services.agent_environment import image_versions_dir

    configured = getattr(settings, "SCITEX_HUB_SLURM_IMAGE_VERSIONS_DIR", "")
    if configured:
        return Path(configured)
    return image_versions_dir() if _same_view() else None


def canonical(path) -> Path:
    """*path* with the shared link replaced by the version it points at."""
    from apps.infra.project_app.services.agent_environment import (
        configured_image_path,
        shared_image,
    )

    configured = configured_image_path()
    if str(path) in (str(configured), str(configured.resolve())):
        return shared_image().resolve()
    return Path(path).resolve()


def _own_container(username: str) -> str:
    from .apptainer_runner import user_container_override

    return user_container_override(username) if username else ""


def _own_node_path(own: str, username: str) -> Optional[str]:
    """The user's own container on the nodes: it must be in the user's folder,
    the one place both sides are known to share, unless paths are the same."""
    from apps.workspace.console_app.views.terminal.config import SLURM_USER_DATA_ROOT
    from config.data_roots import user_data_dir

    path = Path(os.path.normpath(own))
    if _same_view():
        return str(path)
    try:
        inside = path.relative_to(user_data_dir(username))
    except ValueError:
        return None
    return str(SLURM_USER_DATA_ROOT / username / inside)


def node_path(image, *, username: str = "") -> Optional[str]:
    """Where the compute nodes have *image* (a path of the Hub), or ``None``
    when a Workspace of *username* cannot be started on it."""
    from apps.infra.project_app.services.agent_environment import (
        kept_versions,
        shared_image,
    )

    path = canonical(image)
    folder = node_versions_dir()
    if folder is not None and path in {v.resolve() for v in kept_versions()}:
        return str(folder / path.name)
    if path == shared_image().resolve():
        return _shared_node_path()
    own = _own_container(username)
    if own and canonical(own) == path:
        return _own_node_path(own, username)
    return None


def admit(username: str, requested: str) -> Admitted:
    """*requested* (a compute node's path) if *username* may start it.

    The shared image, a kept version, or the user's own container. Raises
    :class:`ImageRefused` for anything else, an empty path included.
    """
    from apps.infra.project_app.services.agent_environment import (
        kept_versions,
        shared_image,
    )

    offered = [shared_image(), *kept_versions()]
    for image in offered:
        node = node_path(image)
        if node is not None and requested == node:
            return Admitted(node, str(image))
    if requested and requested == _shared_node_path():
        image = shared_image()
        return Admitted(node_path(image) or requested, str(image))
    own = _own_container(username)
    if own and requested and requested == node_path(own, username=username):
        return Admitted(requested, own)
    logger.error("Workspace image refused for %s: %r", username, requested)
    raise ImageRefused("This image is not one this server offers.")


def named_version(recorded: Optional[str]) -> Optional[str]:
    """*recorded* (``recorded_allocation_image``) when it names a version.

    A Workspace started while the Hub could not see the images is recorded on
    the shared link itself; where that link points now says nothing about it.
    """
    from apps.infra.project_app.services.agent_environment import (
        configured_image_path,
    )

    link = configured_image_path()
    if not recorded or (recorded == str(link) and link.is_symlink()):
        return None
    return recorded


def running_image_id(job_id: str) -> str:
    """The ID of the image Workspace job *job_id* runs, ``""`` if not known."""
    from apps.infra.project_app.services.agent_environment import version_name

    from .apptainer_runner import recorded_allocation_image

    recorded = named_version(recorded_allocation_image(job_id))
    return version_name(recorded) if recorded else ""


def project_start_path(project_dir, *, username: str) -> str:
    """The compute node's path of the image *username*'s Workspace starts on
    for the project in *project_dir* (``agent_environment.project_image``).

    Raises ``user_workspace.WorkspaceUnavailable`` when the project's version
    is no longer kept or cannot be started here.
    """
    from apps.infra.project_app.services.agent_environment import project_image

    from .user_workspace import not_startable

    image = project_image(project_dir, username=username)
    path = node_path(image["path"], username=username)
    if path is None:
        raise not_startable(image)
    return path


def terminal_start_path(project_dir, *, username: str) -> tuple[str, str]:
    """``(path, "")``, or ``("", why)`` when the project's image cannot start.

    For a terminal: it attaches to a running Workspace whatever its image, so
    *why* matters only if one would have to be started; the broker then
    refuses the empty path.
    """
    from .user_workspace import WorkspaceUnavailable

    try:
        return project_start_path(project_dir, username=username), ""
    except WorkspaceUnavailable as exc:
        return "", exc.message


def terminal_note(job_id: str, project_dir, *, username: str, language: str) -> str:
    """What a terminal opened for a project in Workspace job *job_id* says when
    that runs another image than the project's; ``""`` when it is the same or
    not known. One line, in *language* (English for an unknown one)."""
    from django.utils import translation
    from django.utils.translation import gettext as _

    from apps.infra.project_app.services.agent_environment import (
        project_image,
        version_name,
    )

    from .apptainer_runner import recorded_allocation_image
    from .user_workspace import WorkspaceUnavailable

    recorded = named_version(recorded_allocation_image(job_id))
    if recorded is None:
        return ""
    try:
        language = translation.get_supported_language_variant(language)
    except LookupError:
        language = "en"
    with translation.override(language):
        running = {"running": version_name(recorded) or "unversioned"}
        try:
            image = project_image(project_dir, username=username)
        except WorkspaceUnavailable as exc:
            text = _("This terminal runs on %(running)s.") % running
            text = f"{text} {exc.message}"
        else:
            if canonical(image["path"]) == canonical(recorded):
                return ""
            text = _(
                "This terminal runs on %(running)s; this project uses %(needed)s. "
                "To change it, stop your SciTeX Workspace on its page, then press "
                "Start here."
            ) % {**running, "needed": image["id"] or "unversioned"}
    # The project's record is its members' to edit: no control characters.
    return "".join(c for c in text if c.isprintable())


# EOF
