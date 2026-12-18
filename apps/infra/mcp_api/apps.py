# -*- coding: utf-8 -*-
# File: apps/infra/mcp_api/apps.py
"""Django app config for MCP REST API bridge."""

from django.apps import AppConfig


class McpApiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.infra.mcp_api"
    verbose_name = "MCP REST API"

    def ready(self):
        """Deny store-bound tools, then build URL patterns from discovered tools.

        The denial goes on the shared umbrella server BEFORE discovery, so
        neither the REST bridge nor ``/mcp`` (config/asgi.py, same server
        object) exposes a tool that would open the process environment's store
        (see ``store_bound``).
        """
        from . import urls as urls_module
        from .store_bound import install

        try:
            from scitex.mcp_server import mcp as umbrella
        except ImportError:
            umbrella = None
        if umbrella is not None:
            install(umbrella)
        urls_module._build_urlpatterns()


# EOF
