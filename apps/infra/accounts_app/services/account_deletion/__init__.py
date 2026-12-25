"""Delete a user account and every artifact it owns -- one service, audited.

``request.user.delete()`` alone removed the database rows but left the
workspace directory, the Gitea user with its repositories, and the Clew store
tenant behind (UX audit M11). Everything a user owns is removed here, in this
order:

1. **revoke** -- deactivate the account, drop every session (not only the
   current one), API keys, OAuth/social tokens and SSH keys. The account is
   unusable from this point on, whatever happens next.
2. **external artifacts** -- the Gitea user with its repositories (purge),
   the Clew store tenant (namespace + login), and the per-user directories.
3. **database** -- the user row and its cascade. Only when step 2 fully
   succeeded: the deactivated row keeps the username reserved, so nobody can
   register the name and inherit a half-deleted workspace or Gitea account.

Every step is recorded on an :class:`AccountDeletion` row (who, when, what,
per-artifact outcome). A failed step raises :class:`AccountDeletionIncomplete`
after the record is saved -- never a silent success -- and
``manage.py purge_deleted_user`` re-runs the same steps. Re-running is safe:
an artifact that is already gone is recorded as ``absent``.
"""

from ._artifacts import (
    remove_tree_within,
    remove_user_artifact_dirs,
    user_artifact_dirs,
)
from ._orphans import find_orphans, orphan_counts, purge_orphan
from ._record import AccountDeletionIncomplete, AccountDeletionRefused
from ._service import delete_user_account, retry_account_deletion

__all__ = [
    "AccountDeletionIncomplete",
    "AccountDeletionRefused",
    "delete_user_account",
    "find_orphans",
    "orphan_counts",
    "purge_orphan",
    "remove_tree_within",
    "remove_user_artifact_dirs",
    "retry_account_deletion",
    "user_artifact_dirs",
]
