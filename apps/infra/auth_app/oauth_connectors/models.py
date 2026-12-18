"""The OAuth clients remote MCP connectors registered themselves (RFC 7591).

Registered under the ``auth_app`` label (imported from ``auth_app/models.py``),
like ``account_switching.models``.
"""

from __future__ import annotations

from django.db import models


class ConnectorClient(models.Model):
    """A self-registered public OAuth client of a remote MCP connector.

    The Application row is django-oauth-toolkit's; this row marks it as
    registered by an anonymous connector (Claude custom connector, ChatGPT
    app, mcp-remote...), which the Hub never reviewed: such a client may ask
    only for /api/v1 scopes, always gets the consent screen, and is deleted
    with its tokens once unused for ``OAUTH_CONNECTORS["unused_days"]``.
    """

    application = models.OneToOneField(
        "oauth2_provider.Application",
        on_delete=models.CASCADE,
        related_name="connector_client",
    )
    registered_ip = models.CharField(max_length=64, blank=True)
    registered_at = models.DateTimeField(auto_now_add=True)
    #: The last token issued to it (code exchange or refresh); NULL = never.
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = "auth_app"
        ordering = ("-registered_at",)

    def __str__(self) -> str:
        return f"{self.application.name or '(unnamed)'} [{self.application.client_id}]"

    @property
    def redirect_hosts(self) -> list:
        from urllib.parse import urlsplit

        return sorted(
            {urlsplit(u).netloc for u in self.application.redirect_uris.split()}
        )
