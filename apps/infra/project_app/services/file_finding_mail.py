"""One mail to a project's owner about what the virus scan found.

Each finding is told once. A mail that could not be sent is tried again after
:data:`TRY_AGAIN`. The Hub stores no language for an account, so the mail says
everything in English and then in Japanese.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.utils import timezone, translation
from django.utils.html import escape
from django.utils.translation import gettext as _

from .email_common import CONTACT_EMAIL
from .email_service import EmailService

logger = logging.getLogger(__name__)

TRY_AGAIN = timedelta(hours=6)
#: This many files are named in one mail; the project page names them all.
_NAMED = 20


def _paragraphs(project, findings) -> list[str]:
    files = [f"- {f.shown_path}: {f.name}" for f in findings[:_NAMED]]
    if len(findings) > _NAMED:
        files.append(_("and %(n)s more") % {"n": len(findings) - _NAMED})
    on_git = _(
        "Your project is public. If you pushed such a file, everyone can still open "
        "it on our Git server, also in older versions. To stop this, remove the "
        "file from the whole Git history and push again, or make the project "
        "private. Deleting it in a new commit is not enough."
    )
    return [
        _("Our virus scan found something in these files of your project %(project)s:")
        % {"project": project.name},
        "\n".join(files),
        _(
            "Other people cannot open these files on the pages of SciTeX now. "
            "You and the other members of the project still can."
        ),
        *([on_git] if project.visibility == "public" else []),
        _(
            "What to do: delete each file, or replace it with a clean one, which "
            "others can open after the next scan. "
            "If you use Git, commit and push that too. "
            "If you think the scan is wrong, write to %(contact)s."
        )
        % {"contact": CONTACT_EMAIL},
        _("Your project: %(url)s")
        % {"url": settings.SITE_URL.rstrip("/") + project.get_absolute_url()},
    ]


def tell_owner(project, findings) -> bool:
    """Mail the owner the *findings* not told yet; whether a mail went out."""
    now = timezone.now()
    new = [
        f
        for f in findings
        if f.told_at is None
        and (f.mail_tried_at is None or f.mail_tried_at < now - TRY_AGAIN)
    ]
    if not new:
        return False
    parts = []
    for language in ("en", "ja"):
        with translation.override(language):
            parts += _paragraphs(project, new)
    sent, detail = False, "the owner has no address"
    if project.owner.email:
        with translation.override("en"):
            subject = _("SciTeX: the virus scan found something in your project")
        sent, detail = EmailService.send_email(
            to_email=project.owner.email,
            subject=subject,
            html_content="".join(
                "<p>{}</p>".format(escape(part).replace("\n", "<br>")) for part in parts
            ),
            plain_content="\n\n".join(parts) + "\n",
            purpose="file_finding",
        )
    if not sent:
        logger.error("project %s: owner not told of a finding: %s", project.pk, detail)
    for finding in new:
        finding.mail_tried_at = now
        finding.told_at = now if sent else None
        finding.save(update_fields=["mail_tried_at", "told_at"])
    return sent


# EOF
