"""Background work about what people did to a project (``services.project_acts``)."""

from celery import shared_task


@shared_task(
    bind=True,
    name="apps.infra.project_app.tasks.tell_owner_of_act",
    ignore_result=True,
    soft_time_limit=120,
    time_limit=180,
    max_retries=6,
    default_retry_delay=900,
)
def tell_owner_of_act(self, event_id: int, owner_id: int) -> bool:
    """One mail to the owner; tried again when it could not be sent."""
    from django.contrib.auth.models import User

    from apps.infra.project_app.services.act_mail import tell_owner

    owner = User.objects.filter(pk=owner_id).first()
    if owner is None:
        return False
    sent = tell_owner(event_id, owner)
    if not sent and not self.request.called_directly and not self.request.is_eager:
        raise self.retry()
    return sent
