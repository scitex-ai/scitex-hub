"""One mail to a project's owner about keys that were saved in it.

Sent in the background after the change. Each place is told once: a row is
claimed (``told_at``) before the mail goes out, so two workers never both send
it, and is given back when the mail could not be sent. The mail names the file,
the line and the kind of key, never the key. The Hub stores no language for an
account, so it says everything in English and then in Japanese. Like the other
mails about an account's safety it has no opt-out; an answer on the project's
page ("not a real key") ends it for that place.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.db import transaction
from django.utils import timezone, translation
from django.utils.html import escape
from django.utils.translation import gettext as _

from ..models import KeyFinding
from .email_service import EmailService
from .key_findings import open_findings, page_url

logger = logging.getLogger(__name__)

#: This many places are named in one mail; the project's page names them all.
_NAMED = 20


def in_background(task, *args) -> None:
    """Run a Celery *task* after the change is in the database.

    Inline when the queue cannot be reached (and in test runs): a queue that
    is down must not swallow the news.
    """

    def run():
        from kombu.exceptions import OperationalError as BrokerError

        if getattr(settings, "CELERY_TASK_ALWAYS_EAGER", False):
            task(*args)
            return
        try:
            task.delay(*args)
        except (BrokerError, OSError) as exc:
            logger.warning("queue unavailable (%s): run inline", type(exc).__name__)
            task(*args)

    transaction.on_commit(run)


def tell_owner_later(project) -> None:
    from ..tasks.key_tasks import tell_owner_of_keys

    in_background(tell_owner_of_keys, project.pk)


def _paragraphs(project, findings: list[KeyFinding]) -> list[str]:
    named = [
        "- "
        + _("%(kind)s in %(path)s, line %(line)s")
        % {"kind": f.kind, "path": f.path, "line": f.line}
        for f in findings[:_NAMED]
    ]
    if len(findings) > _NAMED:
        named.append("- " + _("and %(n)s more") % {"n": len(findings) - _NAMED})
    public = project.visibility == "public"
    return [
        _("We found a key in your project %(project)s:") % {"project": project.name},
        "\n".join(named),
        _("The project is public, so everyone can read it.")
        if public
        else _(
            "The change was saved. The project is private, so only its members can read it."
        ),
        _(
            "What to do: make a new key at the service, stop using this one, and "
            "take it out of the file. Keep keys outside the project."
        ),
        _("Not a real key? You can say so here: %(url)s") % {"url": page_url(project)},
        _("We write to you only once about each place."),
    ]


def tell_owner(project) -> bool:
    """Mail the owner the places not told yet; whether a mail went out."""
    waiting = open_findings(project).filter(saved=True, told_at__isnull=True)
    with transaction.atomic():
        findings = list(waiting.select_for_update(skip_locked=True))
        ids = [f.pk for f in findings]
        KeyFinding.objects.filter(pk__in=ids).update(told_at=timezone.now())
    if not findings:
        return False
    parts = []
    for language in ("en", "ja"):
        with translation.override(language):
            parts += _paragraphs(project, findings)
    sent, detail = False, "the owner has no address"
    if project.owner.email:
        with translation.override("en"):
            subject = _("SciTeX: a key was found in your project")
        sent, detail = EmailService.send_email(
            to_email=project.owner.email,
            subject=subject,
            html_content="".join(
                "<p>{}</p>".format(escape(part).replace("\n", "<br>")) for part in parts
            ),
            plain_content="\n\n".join(parts) + "\n",
            purpose="key_finding",
        )
    if not sent:
        logger.error("project %s: owner not told of a key: %s", project.pk, detail)
        KeyFinding.objects.filter(pk__in=ids).update(told_at=None)
    return sent


# EOF
