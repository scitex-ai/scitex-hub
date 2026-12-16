"""The views of connector registration, consent and server metadata."""

from __future__ import annotations

from urllib.parse import urlsplit

from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_exempt
from oauth2_provider.compat import login_not_required
from oauth2_provider.views import (
    AuthorizationView,
    OAuthProtectedResourceMetadataView,
    OAuthServerMetadataView,
)

from . import service


def _public_origin(request) -> str:
    """The Hub's public origin: the OAuth issuer's, else the request's."""
    from oauth2_provider.settings import oauth2_settings

    issuer = oauth2_settings.OIDC_ISS_ENDPOINT
    if issuer:
        parts = urlsplit(issuer)
        return f"{parts.scheme}://{parts.netloc}"
    return request.build_absolute_uri("/").rstrip("/")


@csrf_exempt
@login_not_required
def register(request):
    """POST /oauth/connectors/register (RFC 7591, connectors only)."""
    return service.register(request)


class ConnectorAuthorizationView(AuthorizationView):
    """DOT's /oauth/authorize/, with the connector safeguards on consent.

    A self-registered connector always gets the consent screen (its
    ``approval_prompt=auto`` is ignored), and the screen names the client and
    the host it will send the person back to, flagged as not reviewed by
    SciTeX. Every other client behaves exactly as before.
    """

    template_name = "oauth2_provider/authorize.html"

    def _application(self, request):
        from oauth2_provider.models import get_application_model

        client_id = request.GET.get("client_id") or request.POST.get("client_id")
        if not client_id:
            return None
        return get_application_model().objects.filter(client_id=client_id).first()

    def get(self, request, *args, **kwargs):
        application = self._application(request)
        if service.is_connector(application):
            query = request.GET.copy()
            query["approval_prompt"] = "force"
            request.GET = query
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        application = context.get("application")
        redirect_uri = context.get("redirect_uri") or ""
        context["redirect_host"] = urlsplit(redirect_uri).netloc
        context["is_connector"] = service.is_connector(application)
        return context


@method_decorator(login_not_required, name="dispatch")
class ServerMetadataView(OAuthServerMetadataView):
    """RFC 8414 metadata that also names the connector registration endpoint."""

    def get(self, request, *args, **kwargs):
        import json

        response = super().get(request, *args, **kwargs)
        data = json.loads(response.content)
        data["registration_endpoint"] = _public_origin(request) + reverse(
            "oauth-connectors-register"
        )
        response.content = json.dumps(data)
        response["Content-Length"] = str(len(response.content))
        return response


@method_decorator(login_not_required, name="dispatch")
class ResourceMetadataView(OAuthProtectedResourceMetadataView):
    """RFC 9728 metadata of hosted MCP: the /api/v1 scopes a connector may ask.

    Connectors request what this lists, so it names only the v1 scopes (no
    OpenID ones, which a self-registered connector is not offered).
    """

    def get_resource(self, request):
        """``<site>/<resource path>``, anchored on the issuer's origin.

        Behind a proxy that does not forward the scheme (dev), the request
        URL says ``http``; the resource a connector compares with the URL it
        was given must be the public ``https`` one.
        """
        origin = _public_origin(request)
        marker = "/.well-known/oauth-protected-resource"
        suffix = request.path.partition(marker)[2].strip("/")
        return f"{origin}/{suffix}" if suffix else origin

    def get_scopes_supported(self):
        from apps.infra.accounts_app.services.api_oauth import api_scope_choices

        return sorted(api_scope_choices())
