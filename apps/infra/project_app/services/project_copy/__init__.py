"""Copy a project, files and history, to another account or under a new name.

Operator, 2026-12-12 ("1B"): the owner of a project can give a full copy of it
to another account (or to themselves under a new name). The copy is a new,
independent, PRIVATE project owned by the target: its own Gitea repository
with the source's complete history (every branch and tag), and its own
working tree holding everything the source's tree holds, committed or not --
``data/``, Live Paper bundles, scratch files.

The source is only ever READ. Its history is fetched from the source
repository's path (git's local transport runs ``upload-pack`` there, which
writes nothing), and its working tree is walked and read; nothing under the
source is written, renamed or re-permissioned.

Rules, each pinned by ``tests/apps/project_app/test_project_copy.py``:

* owner only (:func:`plan_copy`): no one else can copy a project, and the
  target cannot pull a copy of someone else's project;
* the new name passes the project-name rule and is free in the target account;
* the target's project-count and storage quotas are checked against the
  copy's full size (working tree plus repository) before anything is made;
* a project that holds a file with a virus finding is copied only to one of
  its members (:func:`_common.check_findings`);
* the working-tree walk never follows a symlink. A symlink is recreated only
  when its text is relative and it resolves inside the project; any other
  symlink, a nested repository's ``.git``, and anything that is not a regular
  file or directory is left out and listed in ``ProjectCopy.skipped``;
* every file is opened with ``O_NOFOLLOW`` at both ends and written with
  ``O_EXCL`` under a fresh directory, so nothing can be redirected outside it;
* a failed copy removes everything it made (``discard_failed_creation``).

One ``ProjectCopy`` row per copy carries the progress the status page shows
and is the audit record afterwards.

Modules: ``_common`` (refusal, path containment, tree scan), ``_plan`` (the
checks made in the request), ``_run`` (the copy itself, in a worker thread).
"""

from ._common import CopyRefused, scan
from ._plan import PendingCopies, plan_copy
from ._run import run_copy, start_copy

__all__ = [
    "CopyRefused",
    "PendingCopies",
    "plan_copy",
    "run_copy",
    "scan",
    "start_copy",
]
