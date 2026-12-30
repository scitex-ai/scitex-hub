#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""What the assistant pane needs from the server while the page renders."""

from __future__ import annotations

from django import template

from apps.infra.llm_app import chat_limits as limits
from apps.infra.llm_app.assistant.chat_only import chat_only

register = template.Library()


@register.simple_tag
def chat_limits() -> dict:
    """The limits of one chat request (``llm_app/chat_limits.py``)."""
    return {
        "request_bytes": limits.MAX_CHAT_HTTP_BODY_BYTES,
        "images": limits.MAX_CHAT_IMAGES,
        "image_mb": limits.MAX_CHAT_IMAGE_FILE_MB,
    }


@register.simple_tag
def assistant_chat_only(user) -> bool:
    """Whether *user* limited the assistant to conversation."""
    return chat_only(user)


# EOF
