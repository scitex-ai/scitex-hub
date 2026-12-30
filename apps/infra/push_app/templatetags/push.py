"""Notifications on this device, as the pages show them."""

from django import template
from django.conf import settings

from apps.infra.push_app.models import PushSubscription
from apps.infra.push_app.services import push_ready
from apps.infra.push_app.services.keeper import keeper_notifies

register = template.Library()


def _device_context(user) -> dict:
    devices = list(PushSubscription.objects.filter(user=user))
    return {
        "devices": devices,
        "fingerprints": " ".join(device.fingerprint for device in devices),
        "server_key": settings.PUSH_VAPID_PUBLIC_KEY,
    }


@register.inclusion_tag("push_app/section.html", takes_context=True)
def push_section(context):
    """The settings section."""
    return {"push_ready": push_ready(), **_device_context(context["request"].user)}


@register.inclusion_tag("push_app/keeper_hint.html", takes_context=True)
def keeper_push_hint(context):
    """One line on the approval page while this device is not set up."""
    return {
        "offered": keeper_notifies(),
        **_device_context(context["request"].user),
    }
