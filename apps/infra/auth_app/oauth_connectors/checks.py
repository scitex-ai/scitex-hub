"""System check: connector registration needs its rate-limit peer configured.

With registration on and no ``OAUTH_CONNECTOR_PROXY_PEERS``, every request
that reaches Django through the tunnel is keyed on the tunnel's own address,
so all connectors share one registration bucket (and one client can use it
up). Django runs system checks at startup and in ``manage.py check``.
"""

from __future__ import annotations

from django.core.checks import Tags, Warning, register

PEERS_MISSING = "auth_app.W_OAUTH_CONNECTOR_PROXY_PEERS"


@register(Tags.security)
def connector_proxy_peers_check(app_configs=None, **kwargs):
    from django.conf import settings

    enabled = bool(getattr(settings, "OAUTH_CONNECTOR_REGISTRATION_ENABLED", False))
    peers = getattr(settings, "OAUTH_CONNECTOR_PROXY_PEERS", ()) or ()
    if enabled and not peers:
        return [
            Warning(
                "MCP connector registration is on but OAUTH_CONNECTOR_PROXY_PEERS "
                "is empty: every registration behind the tunnel shares one "
                "rate-limit bucket.",
                hint="Set SCITEX_HUB_OAUTH_CONNECTOR_PROXY_PEERS to the tunnel "
                "(cloudflared) peer CIDRs, or turn registration off.",
                id=PEERS_MISSING,
            )
        ]
    return []
