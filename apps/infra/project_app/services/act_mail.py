"""One mail to a project's owner: somebody else published, hid or deleted it.

As the mail about keys (``key_mail``): the Hub stores no language for an account,
so it says everything in English and then in Japanese, and it has no opt-out. The
line in the audit trail is claimed before the mail goes out, so it is told once,
and given back when the mail could not be sent.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.db import transaction
from django.utils import translation
from django.utils.html import escape
from django.utils.translation import gettext as _

from ..models import GuestAccessEvent
from .email_service import EmailService
from .project_acts import DELETED

logger = logging.getLogger(__name__)
_TOLD = "owner_told"


def _paragraphs(event) -> list[str]:
    names = {"who": event.detail["by"], "project": event.detail["project"]}
    if event.action == DELETED:
        return [
            _("%(who)s deleted your project %(project)s.") % names,
            _("Its files and its Git repository are gone and cannot be brought back."),
            _("%(who)s could do this because their role was: Manage.") % names,
        ]
    public = event.detail["visibility"] == "public"
    return [
        (
            _("%(who)s made your project %(project)s public. Everybody can read it.")
            if public
            else _("%(who)s made your project %(project)s private.")
        )
        % names,
        _("You can change this, and the roles of its members, here: %(url)s")
        % {"url": f"{settings.SITE_URL.rstrip('/')}/{names['project']}/settings/"},
    ]


def _claim(event_id: int):
    with transaction.atomic():
        event = GuestAccessEvent.objects.select_for_update().filter(pk=event_id).first()
        if event is None or event.detail.get(_TOLD):
            return None
        event.detail[_TOLD] = True
        event.save(update_fields=["detail"])
    return event


def tell_owner(event_id: int, owner) -> bool:
    """Mail *owner* what the line says; False when it has to be tried again."""
    if not owner.email:
        logger.warning("audit line %s: the owner has no address", event_id)
        return True
    event = _claim(event_id)
    if event is None:
        return True
    parts = []
    for language in ("en", "ja"):
        with translation.override(language):
            parts += _paragraphs(event)
    with translation.override("en"):
        subject = (
            _("SciTeX: your project was deleted")
            if event.action == DELETED
            else _("SciTeX: who can see your project was changed")
        )
    sent, detail = EmailService.send_email(
        to_email=owner.email,
        subject=subject,
        html_content="".join(f"<p>{escape(part)}</p>" for part in parts),
        plain_content="\n\n".join(parts) + "\n",
        purpose="project_act",
    )
    if not sent:
        logger.error("audit line %s: owner not told: %s", event_id, detail)
        event.detail[_TOLD] = False
        event.save(update_fields=["detail"])
    return sent


# EOF
