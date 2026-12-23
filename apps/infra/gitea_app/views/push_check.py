"""The Git server asks, before it accepts a push: does it bring in a key?

``deployment/docker/common/gitea/hooks/pre-receive`` sends the text of the new
commits and waits for the answer. Its body::

    scitex-push-check 1
    <owner>
    <repository>
    <public | private | unknown>      what the Git server shows to everyone
    <an empty line>
    <git log -p -c ... of the new commits>

It is signed like every call from Gitea (``X-Gitea-Signature``). The answer is
signed too, together with the question's signature, so the hook takes no other
answer for the Hub's: ``ok``, or ``stopped`` and the words for the user.

The Git server calls the Hub directly. A call through the public front door is
not from it: the front door says whom it speaks for, and nobody outside can take
that away. Such a call ends before its body, up to 200 MB, is read.
"""

from __future__ import annotations

import logging
import tempfile

from django.http import HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from ..webhook_auth import (
    SIGNATURE_HEADER,
    gitea_webhook_secret,
    reject_unsigned_gitea_stream,
    sign_gitea_body,
)

logger = logging.getLogger(__name__)

ANSWER_HEADER = "X-Scitex-Answer-Signature"
_FIRST_LINE = b"scitex-push-check 1"
#: The hook sends at most 200 MB of changes (``max_bytes`` there), and its head.
MAX_BYTES = 201_000_000
_HEAD_LINE = 1_000
#: What the front door (nginx, Cloudflare) adds to every call it passes on.
_FROM_OUTSIDE = ("X-Forwarded-For", "X-Real-IP", "CF-Connecting-IP")


def _answer(request, text: str) -> HttpResponse:
    body = text.encode("utf-8")
    question = request.headers[SIGNATURE_HEADER].lower().encode("ascii")
    reply = HttpResponse(body, content_type="text/plain; charset=utf-8")
    reply[ANSWER_HEADER] = sign_gitea_body(
        question + b"\n" + body, gitea_webhook_secret()
    )
    return reply


@csrf_exempt
@require_POST
def push_check(request):
    """``ok``, or ``stopped`` with what the user should do."""
    from apps.infra.project_app.services.keys_in_changes import check_push

    if any(name in request.headers for name in _FROM_OUTSIDE):
        return HttpResponse("Not found.", status=404)
    with tempfile.TemporaryFile() as body:
        denied = reject_unsigned_gitea_stream(request, body, MAX_BYTES)
        if denied:
            return denied
        head = [body.readline(_HEAD_LINE).rstrip(b"\n") for _ in range(5)]
        if head[0] != _FIRST_LINE or head[4]:
            return HttpResponse("Not a push check.", status=400)
        owner, repository, shown = (h.decode("utf-8", "replace") for h in head[1:4])
        message = check_push(owner, repository, body, public=shown == "public")
    return _answer(request, f"stopped\n{message}" if message else "ok\n")


# EOF
