"""Remove a deleted project's working tree once the deletion has committed.

Deleting a Project removes its row and (signals/gitea_repository.py) its
Gitea repository; the working tree under ``data/users/<owner>/proj/<slug>``
(or the organization's ``proj/``) used to stay on disk for good.

The tree is removed immediately, not moved to a trash: the repository holding
the history is purged at the same moment and the delete page tells the user
the files go with it, so a kept copy could not be restored as a project. This
follows account deletion (accounts_app.services.account_deletion), which also
removes per-user directories outright.

The removal runs in ``transaction.on_commit``: a request that rolls back
leaves the files where they were. It is confined to the one direct child of
the owner's project root (services.filesystem.operations.remove_project_tree).
"""

import logging
from pathlib import Path

from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from ..models import Project

logger = logging.getLogger(__name__)


def _still_owned(project_id: int, base_filter: dict, slug: str) -> bool:
    """True when a remaining project maps to the same directory."""
    return (
        Project.objects.filter(slug=slug, **base_filter).exclude(pk=project_id).exists()
    )


def _remove_tree(project_id: int, base: Path, base_filter: dict, slug: str) -> None:
    from ..services.filesystem.operations import remove_project_tree

    if _still_owned(project_id, base_filter, slug):
        logger.warning(
            "Kept %s/%s: another project still uses this directory", base, slug
        )
        return
    try:
        removed = remove_project_tree(base, slug)
    except Exception:
        logger.exception(
            "Could not remove the working tree of deleted project %s/%s; "
            "remove it by hand",
            base,
            slug,
        )
        return
    if removed is not None:
        logger.info("Removed working tree of deleted project: %s", removed)


def _forget_kept(project_id: int) -> None:
    from ..services.start_over import forget

    try:
        forget(project_id)
    except Exception:
        # The daily task deletes what belongs to no project any more.
        logger.exception("Kept things of deleted project %s remain", project_id)


@receiver(post_delete, sender=Project)
def forget_what_start_over_kept(sender, instance, **kwargs):
    """What "Start over" took from the project goes with it, after commit."""
    project_id = instance.pk
    transaction.on_commit(lambda: _forget_kept(project_id))


@receiver(post_delete, sender=Project)
def remove_project_working_tree(sender, instance, **kwargs):
    """Schedule removal of the deleted project's directory after commit."""
    from ..services.filesystem.operations import is_single_path_segment
    from ..services.filesystem.paths import get_project_base_path

    try:
        if instance.is_org_owned:
            base_filter = {"org_owner_id": instance.org_owner_id}
            owner_name = instance.org_owner.slug
        else:
            base_filter = {"owner_id": instance.owner_id, "org_owner__isnull": True}
            owner_name = instance.owner.username
        if not is_single_path_segment(owner_name):
            # A name such as ".." would put the root outside data/users/.
            logger.error(
                "Kept the files of deleted project %s: owner name %r is not "
                "a single path segment",
                instance.pk,
                owner_name,
            )
            return
        base = get_project_base_path(instance)
    except Exception:
        logger.exception(
            "Could not resolve the directory of deleted project %s", instance.pk
        )
        return
    project_id, slug = instance.pk, instance.slug
    transaction.on_commit(lambda: _remove_tree(project_id, base, base_filter, slug))


# EOF
