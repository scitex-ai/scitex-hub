"""Tell a user something on all of their devices."""

from __future__ import annotations

from django.conf import settings
from django.db import transaction
from django.utils import translation

from ..models import PushAnnouncement, PushSubscription

DAY = 24 * 60 * 60


def push_ready() -> bool:
    """True when this deployment has the key that push services ask for."""
    return bool(settings.PUSH_VAPID_PRIVATE_KEY)


def check_path(url: str) -> str:
    """A path on this site; anything that could leave it is refused."""
    if (
        not url.startswith("/")
        or url.startswith("//")
        or "\\" in url
        or not url.isprintable()
    ):
        raise ValueError("a notification opens a path on this site, such as /apps/")
    return url


def payload_for(device: PushSubscription, *, title, body, url: str, tag: str) -> dict:
    with translation.override(device.language or settings.LANGUAGE_CODE):
        return {"title": str(title), "body": str(body), "url": url, "tag": tag}


def notify_user(
    user, *, title, body, url: str, key: str, tag: str = "", ttl: int = DAY
) -> bool:
    """Notify *user* on every device they added; False when nothing was sent.

    ``key`` names the event: the same key is announced to a user once. It is
    never sent. ``tag`` is sent: on a device, a newer notification replaces an
    older one with the same tag. ``ttl`` is how many seconds the push service
    keeps the message for a device that is off.

    The text is readable on a locked screen, so say that something waits, not
    what it is. Pass lazy translations: each device gets its own language.
    """
    check_path(url)
    if not push_ready() or not user.is_active:
        return False
    devices = list(PushSubscription.objects.filter(user=user))
    if not devices:
        return False
    announcement, new = PushAnnouncement.objects.get_or_create(user=user, key=key)
    if not new:
        return False
    from ..tasks import send_push

    def queue():
        try:
            for device in devices:
                payload = payload_for(device, title=title, body=body, url=url, tag=tag)
                send_push.delay(device.pk, payload, ttl)
        except Exception:
            # Not handed over (the broker is away): the next try may announce it.
            announcement.delete()
            raise

    transaction.on_commit(queue)
    return True
