"""Which SciTeX tools the user's container has: listed once per image.

``list`` builds the SciTeX MCP server in a container, which takes seconds, so
its answer is kept in Django's cache keyed by the image's version for
:data:`CATALOGUE_TTL_SECONDS`: the tools change only with the image. For a
project that is the image it runs on (:func:`project_version`, its pinned
version); without one, the shared image's (:func:`image_version`). A turn never waits for it. While the cache is empty the
pane offers no container tools and :func:`request_refresh` lists them in a
daemon thread (the pane's own background mechanism: ``step_runner`` runs
every step in a thread the same way; no task queue worker needs apptainer).
The ``refresh_container_tools`` management command fills it from the Hub's
own Python instead.
"""

from __future__ import annotations

import dataclasses
import logging
import threading
from pathlib import Path
from typing import Callable, Iterable

from django.core.cache import cache

from .container_client import list_command, parse_output

logger = logging.getLogger(__name__)

#: Characters of a tool's description kept (and sent with its tool definition).
DESCRIPTION_CHARS = 300
#: How long a listed catalogue is kept: it changes only with the image.
CATALOGUE_TTL_SECONDS = 30 * 24 * 3600
#: How long one refresh may run before another may start.
REFRESH_LOCK_SECONDS = 15 * 60

# fmt: off
#: Never offered, even when configured: the Hub's own operations already cover
#: hub and cloud (:mod:`.hub_operations`); the rest are fleet or ops tools.
NEVER_OFFERED = frozenset({
    "hub", "cloud", "agent", "cards", "hpc", "container", "tunnel",
    "notification", "dev", "browser", "usage", "skills", "linter", "app",
})
# fmt: on


def tool_group(name: str) -> str:
    """``figrecipe`` for ``figrecipe_plt_plot``: the prefix before the first ``_``."""
    return name.split("_", 1)[0]


@dataclasses.dataclass(frozen=True)
class ToolSpec:
    """One tool as ``list`` reports it."""

    name: str
    description: str = ""
    schema: dict = dataclasses.field(default_factory=dict)

    @property
    def group(self) -> str:
        return tool_group(self.name)


def image_version() -> str:
    """The shared image's version (the cache key); ``unversioned`` if unknown."""
    from apps.infra.project_app.services.agent_environment import current_image

    return current_image().get("version") or "unversioned"


def project_version(username: str, project_dir: Path) -> str:
    """The cache key of the image the project runs on (its pinned version)."""
    return _image_of(username, project_dir).get("id") or "unversioned"


def _image_of(username: str, project_dir: Path) -> dict:
    from apps.infra.project_app.services.agent_environment import project_image

    return project_image(Path(project_dir), username=username)


def image_label(image: dict) -> str:
    """``<id> (pinned)``: shown with each container tool's result."""
    from apps.infra.project_app.services.agent_environment import image_label as label

    return label(image)


def _key(version: str) -> str:
    return f"assistant:container-tools:{version}"


def catalogue(version: str) -> list[ToolSpec] | None:
    """The listed tools of image *version*, or ``None`` when not listed yet."""
    stored = cache.get(_key(version))
    if not isinstance(stored, list):
        return None
    return [
        ToolSpec(t["name"], str(t.get("description") or ""), t.get("schema") or {})
        for t in stored
        if isinstance(t, dict) and isinstance(t.get("name"), str)
    ]


def store_catalogue(version: str, tools: Iterable[dict]) -> int:
    """Keep ``list``'s tools for image *version* (never-offered groups dropped)."""
    kept = [
        {
            "name": t["name"],
            "description": str(t.get("description") or "")[:DESCRIPTION_CHARS],
            "schema": t.get("schema") if isinstance(t.get("schema"), dict) else {},
        }
        for t in tools
        if isinstance(t, dict)
        and isinstance(t.get("name"), str)
        and tool_group(t["name"]) not in NEVER_OFFERED
    ]
    cache.set(_key(version), kept, timeout=CATALOGUE_TTL_SECONDS)
    return len(kept)


def listed_tools(result: dict) -> list[dict]:
    """The tools of a ``list`` run's runner result; raises with the reason."""
    payload, error = parse_output(result)
    if error:
        raise RuntimeError(error)
    if not isinstance(payload, list):
        reason = payload.get("content") if isinstance(payload, dict) else payload
        raise RuntimeError(f"The tools could not be listed: {reason}")
    return payload


def refresh_catalogue(
    username: str,
    project_dir: Path,
    *,
    runner: Callable | None = None,
    timeout: int | None = None,
) -> int:
    """Run ``list`` in the project's image and keep it under that image's
    version (``agent_environment.project_image``); returns the count."""
    from apps.workspace.console_app.services.apptainer_runner import allocation_runs

    from .container_operations import default_runner, timeout_seconds

    timeout = timeout or timeout_seconds()
    image = _image_of(username, project_dir)
    result = (runner or default_runner())(
        username,
        list_command(timeout),
        Path(project_dir),
        timeout=timeout,
        attach=allocation_runs(image["path"], username),
        container_path=image["path"],
    )
    return store_catalogue(image.get("id") or "unversioned", listed_tools(result))


def request_refresh(username: str, project_dir: Path) -> bool:
    """Start one :func:`refresh_catalogue` in a daemon thread (False: one runs)."""
    lock = f"{_key(project_version(username, project_dir))}:refreshing"
    if not cache.add(lock, 1, timeout=REFRESH_LOCK_SECONDS):
        return False

    def work():
        from django.db import close_old_connections

        try:
            logger.info(
                "container tools listed: %d", refresh_catalogue(username, project_dir)
            )
        except Exception:  # noqa: BLE001 - a background refresh only logs
            logger.exception("container tools could not be listed")
        finally:
            cache.delete(lock)
            close_old_connections()

    threading.Thread(target=work, daemon=True, name="container-tools").start()
    return True


# EOF
