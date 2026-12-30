#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: apps/llm_app/consumers.py
"""WebSocket consumer that brings page steps to the user's browser."""

import json

from channels.generic.websocket import AsyncWebsocketConsumer


class PageStepsConsumer(AsyncWebsocketConsumer):
    """Relay of page steps from the user's own agents to the user's browser.

    Flow:
        1. Browser connects → joins the group from relay_groups.relay_group_for
        2. MCP tool calls POST /llm/api/ui-action/
        3. Django view sends the steps to the group
        4. This consumer forwards them to the browser, which asks the user
           before a click or a fill (static/shared/ts/components/ui-action)

    The browser sends nothing back.
    """

    async def connect(self):
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            await self.close()
            return

        # The group is keyed on the LEASE, not the username. `visitor-007` is a
        # SEAT recycled across people (pool_manager.py:247), and a socket leaves
        # its group only on disconnect (below) — nothing in the slot-release
        # path closes one. Keying on the username alone therefore delivered a
        # later occupant's frames into the previous occupant's still-open
        # browser. See relay_groups.py for why the lease and not the session.
        from .relay_groups import relay_group_for

        self.username = user.username
        self.steps_group = relay_group_for(user)

        await self.channel_layer.group_add(self.steps_group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if hasattr(self, "steps_group"):
            await self.channel_layer.group_discard(self.steps_group, self.channel_name)

    async def ui_action(self, event):
        """Forward UI action request to browser."""
        await self.send(
            text_data=json.dumps(
                {
                    "type": "ui_action",
                    "steps": event["steps"],
                    "delay_ms": event.get("delay_ms", 900),
                }
            )
        )


# EOF
