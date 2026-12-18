#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""``{% chat_allowance as chat_allowance %}`` — the allowance the composer shows.

Resolved while the page renders, so the line is either right or absent on
arrival; it never waits on a later request.
"""

from __future__ import annotations

from django import template

from apps.infra.llm_app.chat_allowance import allowance_for_request

register = template.Library()


@register.simple_tag(takes_context=True)
def chat_allowance(context) -> dict:
    return allowance_for_request(context.get("request"))


# EOF
