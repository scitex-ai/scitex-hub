"""The paths a container tool's arguments name stay in the project.

The client runs a tool in the project's folder as the Workspace sees it
(``container_client``), so a relative path such as ``figures/x.png`` is the
project's own and the tool creates a missing folder (FigRecipe's saves do).
A path that climbs out (``..``), starts at a home (``~``) or is absolute
outside the project would let a tool write anywhere the Workspace can:
:func:`refusal` names it, and the pane does not run the tool
(``container_run.runner_for``). :func:`project_relative` is also how
``step_files`` reads a reported path back into the project.

A path argument is a string, or a list of strings, under a key ending in
``path``, ``paths``, ``dir`` or ``dirs`` (``output_path``, ``recipe_path``,
``input_paths``, ``out_dir``), anywhere in the arguments.
"""

from __future__ import annotations

from pathlib import PurePosixPath

#: Key endings that mark an argument as a path in the project.
PATH_KEY_ENDINGS = ("path", "paths", "dir", "dirs")


def project_relative(path: str, container_dirs: list[str]) -> str | None:
    """*path* relative to the project, else ``None`` (it leaves the project).

    *container_dirs* are the project's folder as the container sees it; an
    absolute path counts only inside one of them.
    """
    if path.startswith("~") or "\\" in path:
        return None
    pure = PurePosixPath(path)
    if ".." in pure.parts:
        return None
    if not pure.is_absolute():
        return str(pure)
    for base in container_dirs:
        if pure.is_relative_to(base):
            return str(pure.relative_to(base))
    return None


def path_arguments(arguments, found: list | None = None) -> list[tuple[str, str]]:
    """``(key, path)`` for every path argument in *arguments*."""
    found = [] if found is None else found
    if isinstance(arguments, dict):
        for key, value in arguments.items():
            named = isinstance(key, str) and key.lower().endswith(PATH_KEY_ENDINGS)
            values = value if isinstance(value, list) else [value]
            if named and all(isinstance(v, str) for v in values):
                found.extend((key, v) for v in values if v.strip())
            else:
                path_arguments(value, found)
    elif isinstance(arguments, list):
        for value in arguments:
            path_arguments(value, found)
    return found


def refusal(arguments: dict, container_dirs: list[str]) -> str:
    """Why the tool is not run (a path leaves the project), or ``""``."""
    outside = [
        f"{key}={path!r}"
        for key, path in path_arguments(arguments)
        if project_relative(path, container_dirs) is None
    ]
    if not outside:
        return ""
    return (
        "Not run: " + ", ".join(outside) + " is outside the project. Give a "
        "path inside the project, relative to its folder (for example "
        "figures/plot.png), without '..' or '~'."
    )


# EOF
