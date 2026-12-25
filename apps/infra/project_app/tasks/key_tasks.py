"""Background work about keys found in projects (``services.keys_in_changes``)."""

from celery import shared_task


@shared_task(
    name="apps.infra.project_app.tasks.tell_owner_of_keys",
    ignore_result=True,
    soft_time_limit=120,
    time_limit=180,
)
def tell_owner_of_keys(project_id: int) -> bool:
    """One mail about the places the project's owner was not told of yet."""
    from apps.infra.project_app.models import Project
    from apps.infra.project_app.services.key_mail import tell_owner

    project = Project.objects.select_related("owner").filter(pk=project_id).first()
    return tell_owner(project) if project is not None else False


@shared_task(
    name="apps.infra.project_app.tasks.tell_owners_of_keys",
    ignore_result=True,
    soft_time_limit=540,
    time_limit=600,
)
def tell_owners_of_keys() -> int:
    """Try the mails again that could not be sent; how many went out."""
    from apps.infra.project_app.models import KeyFinding

    waiting = (
        KeyFinding.objects.filter(
            saved=True, told_at__isnull=True, not_real_at__isnull=True
        )
        .order_by()
        .values_list("project_id", flat=True)
        .distinct()[:200]
    )
    return sum(bool(tell_owner_of_keys(pk)) for pk in list(waiting))


@shared_task(
    name="apps.infra.project_app.tasks.look_for_keys",
    ignore_result=True,
    soft_time_limit=120,
    time_limit=180,
)
def look_for_keys(project_id: int, root: str, paths: list) -> None:
    """Read the files a program changed in the project, and tell its owner."""
    from apps.infra.project_app.models import Project
    from apps.infra.project_app.services.keys_in_changes import look_at

    project = Project.objects.select_related("owner").filter(pk=project_id).first()
    if project is not None:
        look_at(project, root, paths)
