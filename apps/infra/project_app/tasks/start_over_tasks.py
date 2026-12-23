"""What "Start over, keep my sources" took is deleted for good after 30 days."""

from celery import shared_task


@shared_task(name="apps.infra.project_app.tasks.delete_expired_start_overs")
def delete_expired_start_overs():
    """Runs also while the feature is off: the user was told 30 days."""
    from apps.infra.project_app.services.start_over import delete_expired

    return delete_expired()


# EOF
