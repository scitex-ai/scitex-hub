#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: apps/workspace/writer_app/services/writer/slot_compile.py

"""A whole paper through scitex-writer's own compile, where slots are named.

Every way to compile a paper on the Hub ends in one function of scitex-writer
(``scitex_writer.compile.manuscript`` and its two sisters):

* the Writer editor, and API clients (``/apps/writer/api/compile``): the leaf;
* the tool servers (``/mcp``, ``/api/v1/tools/``): the leaf's tools;
* the assistant's ``writer_compile_pdf`` and ``/compile_full/``: here.

With ``SCITEX_WRITER_COMPILE_SLOTS`` set that function gives the paper to a
separate container. Without it the two in the last line run in the SciTeX
Workspace of the project's owner, as before (``compilation_full_job``).

One person holds one container at most. The editor names the person itself
(the user of the request); every other way does it with :func:`for_person`.
"""

from __future__ import annotations

import os
from contextlib import nullcontext
from pathlib import Path

SLOTS = "SCITEX_WRITER_COMPILE_SLOTS"
RAN_ON = "compiled in a separate container of this server"
#: The endpoint's options scitex-writer's functions take, by document.
_OPTIONS = {
    "manuscript": ("no_figs", "quiet", "verbose"),
    "supplementary": ("no_figs", "quiet"),
    "revision": ("quiet",),
}


def slots_are_named() -> bool:
    """Whether this server compiles papers in separate containers."""
    return bool(os.environ.get(SLOTS, "").strip())


def for_person(user, compile_api=None):
    """Compiles in this ``with`` block are *user*'s, in the queue for a container.

    Without containers there is no queue, and nothing to name. *compile_api*
    replaces ``scitex_writer.compile`` in tests.
    """
    if not slots_are_named():
        return nullcontext()
    return (compile_api or _leaf()).compiling_for(user)


def _claims_store(user, project, compile_api):
    """The project's own claim store for *user*, never the process's."""
    from django.http import HttpRequest
    from scitex_sdk.host import CapabilityUnavailable, store_access

    request = HttpRequest()
    request.user = user
    try:
        access = store_access(request, f"{project.owner.username}/{project.slug}")
    except CapabilityUnavailable:
        return compile_api.ClaimsStore.none()
    return compile_api.ClaimsStore(dsn=access.dsn, project_scope=access.project_scope)


def _leaf():
    """scitex-writer's compile functions; an error when it knows no slots.

    An older scitex-writer would not know the setting and start the engine in
    this process.
    """
    from scitex_writer import compile as compile_api
    from scitex_writer._compile._turned_off import compile_places

    if not compile_places():
        raise RuntimeError(f"{SLOTS} names no folder")
    return compile_api


def compile_in_slot(
    user, project, project_dir, doc_type: str, options: dict, *, timeout, leaf=None
) -> dict:
    """Compile *doc_type* of *project* for *user*; the runner's result.

    ``{success, returncode, stdout, stderr, error, ran_on}``. Raises
    ``WorkspaceUnavailable`` for a user who is not on the project. *leaf*
    replaces ``scitex_writer.compile`` in tests.
    """
    from apps.workspace.console_app.services.workspace_owner import require_access

    require_access(user, project)
    compile_api = leaf or _leaf()
    chosen = {name: bool(options.get(name)) for name in _OPTIONS[doc_type]}
    with for_person(user, compile_api):
        answer = getattr(compile_api, doc_type)(
            str(Path(project_dir)),
            timeout=timeout,
            dark_mode=options.get("color_mode") == "dark",
            claims_store=_claims_store(user, project, compile_api),
            **chosen,
        )
    success = bool(answer.get("success"))
    return {
        "success": success,
        "returncode": answer.get("exit_code"),
        "stdout": answer.get("stdout") or "",
        "stderr": answer.get("stderr") or "",
        "error": None if success else answer.get("error"),
        "ran_on": RAN_ON,
    }


# EOF
