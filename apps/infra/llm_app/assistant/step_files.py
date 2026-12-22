"""What a container tool's step really left in the project, told to the model.

Run12 on dev (2026-12-22): ``figrecipe_plt_line`` returned ``ok`` with
``image_path: "yuko-kyujinbaairitsu-suii.png"``; the model told the user the
figure was saved at the project's root, and no such file was there. A tool's
own claim is not evidence. The evidence is the project's tree before and
after the step (``file_changes.recorded``, ``ActionResult.changed``).

:func:`annotate` adds to a successful container tool's result:

* ``project_files``: the project-relative files the step created or changed;
* ``not_in_project`` and ``warning``: the paths the tool reported
  (``*_path`` / ``path`` values) that are not a file in the project after the
  step, so the model cannot claim a save that is not there.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

#: Most changed files and reported paths named back to the model.
MAX_NAMED = 20
#: Result keys whose string values are paths the tool says it wrote or read.
_PATH_KEY_SUFFIX = "path"


def is_container_tool(action) -> bool:
    """A SciTeX tool that runs in the user's container (not a Hub operation)."""
    return (
        action is not None
        and not action.operation
        and action.workspace_lint is not None
    )


def written(result) -> list[str]:
    """The project-relative files *result*'s step created or modified."""
    return [c.path for c in result.changed if c.event != "delete"]


def reported_paths(data, found: list | None = None) -> list[str]:
    """String values of ``*path`` keys anywhere in a tool's result, once each."""
    found = [] if found is None else found
    if isinstance(data, dict):
        for key, value in data.items():
            if (
                isinstance(key, str)
                and key.lower().endswith(_PATH_KEY_SUFFIX)
                and isinstance(value, str)
                and value.strip()
            ):
                if value not in found:
                    found.append(value)
            else:
                reported_paths(value, found)
    elif isinstance(data, (list, tuple)):
        for value in data:
            reported_paths(value, found)
    return found


def in_project(path: str, root: Path, container_dirs: list[str]) -> str:
    """*path* as a project-relative path when it names a file inside the
    project (*root* on this host; *container_dirs* as the container sees
    it), else ``""``."""
    pure = PurePosixPath(path)
    if pure.is_absolute():
        for base in container_dirs:
            try:
                pure = pure.relative_to(base)
                break
            except ValueError:
                continue
        else:
            return ""
    if ".." in pure.parts:
        return ""
    rel = str(pure)
    return rel if (Path(root) / rel).is_file() else ""


def annotate(result, root: Path | None, container_dirs: list[str]) -> None:
    """State in a successful step's result what it left in the project."""
    if not result.ok or root is None:
        return
    files = written(result)
    result.data["project_files"] = files[:MAX_NAMED]
    absent = [
        p
        for p in reported_paths(result.data.get("result"))
        if not in_project(p, root, container_dirs)
    ]
    if not absent:
        return
    result.data["not_in_project"] = absent[:MAX_NAMED]
    result.data["warning"] = (
        "The tool reported "
        + ", ".join(absent[:MAX_NAMED])
        + " but no such file is in the project after this step. Nothing was "
        "saved there: do not tell the user it was saved. Files this step "
        "really changed in the project are in project_files."
    )


def annotate_step(action, ctx, result) -> None:
    """:func:`annotate` for a writing container tool's step on a project."""
    if not is_container_tool(action) or not action.needs_edit:
        return
    from apps.infra.project_app.models import Project
    from apps.infra.project_app.services.file_changes import project_root

    from .container_run import container_project_dirs

    project = getattr(ctx, "project", None)
    root = project_root(project) if isinstance(project, Project) else None
    if root is None:
        return
    annotate(result, root, container_project_dirs(ctx, root))


# EOF
