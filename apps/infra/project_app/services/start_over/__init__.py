"""Start over, keep my sources: 「資料を残して最初からやり直す」.

Takes away what the apps made in a project and leaves everything else. The
other reset (``project_reset``) puts a project back to its first commit and is a
development aid; this one is for the people who work in it.

* **Only what an app declared goes** (:mod:`._made`). The user sees both lists
  first (:mod:`._plan`). What was published is offered apart and goes only when
  it is picked.
* **Nothing is deleted.** Things are moved to a folder of the Hub outside every
  project, ``<users' data>/.start-over/<project id>/<id>/files``, at the same
  relative paths (:mod:`._kept`). :func:`bring_back` puts them back; what was
  made at the same place meanwhile is never overwritten or mixed with it. After
  :data:`KEPT_DAYS` days :func:`delete_expired` deletes them. With the project
  or its owner's account they go too (:func:`forget`).
* **All or nothing.** When a step fails, what was moved is put back. What cannot
  be put back stays in the Hub's folder, listed and restorable.
* Tracked files that go are recorded in one new commit; history is not
  rewritten, and what the user has staged stays staged.
* The AI pane starts a new conversation, as with the other reset.
* While work of the project runs, nothing happens (``project_work``).

The folder has mode 0700 and lies in no project, no user's folder and no
Workspace: no file route, search, download, Git remote or AI tool gets there.
"""

from ._kept import (
    KEPT_DAYS,
    FolderClosed,
    NotKept,
    bring_back,
    delete_expired,
    forget,
    kept_in,
    kept_runs,
)
from ._made import app_made, made_of
from ._plan import busy_text, describe, may_start_over, plan_of
from ._take import NothingToTake, StartOverFailed, start_over

__all__ = [
    "FolderClosed",
    "KEPT_DAYS",
    "NotKept",
    "NothingToTake",
    "StartOverFailed",
    "app_made",
    "bring_back",
    "busy_text",
    "delete_expired",
    "describe",
    "forget",
    "kept_in",
    "kept_runs",
    "made_of",
    "may_start_over",
    "plan_of",
    "start_over",
]

# EOF
