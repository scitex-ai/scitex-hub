"""The question box of a signed-out visitor: a plain form, answered on the page."""

from __future__ import annotations

import logging

from django.utils.translation import gettext as _

from apps.client_ip import get_client_ip

logger = logging.getLogger("scitex")


def visitor_question(request) -> dict | None:
    """What the box shows, after asking the question of a POST; ``None``: no box."""
    if request.user.is_authenticated:
        return None
    from apps.infra.llm_app.funded_chat import visitor
    from apps.infra.llm_app.funded_chat.service import FundedChatDenied
    from apps.infra.llm_app.views.chat_destination import visitor_question_note

    service = visitor.service_for(get_client_ip(request))
    if service is None:
        return None
    question = ""
    if request.method == "POST":
        question = str(request.POST.get("question", "")).strip()
        question = question[: visitor.MAX_QUESTION_CHARS]
    answer, problem = "", ""
    if question:
        try:
            answer = visitor.ask(service, question)
        except FundedChatDenied as denied:
            if denied.category != "quota_reached":
                problem = _("The AI is busy. Please try again later.")
        except Exception:
            logger.exception("visitor question failed")
            problem = _("The AI is busy. Please try again later.")
    return {
        "question": question,
        "answer": answer,
        "problem": problem,
        "left": service.left(),
        "max_chars": visitor.MAX_QUESTION_CHARS,
        "note": visitor_question_note(service.config.provider),
    }
