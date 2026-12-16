"""The views of connector registration, consent and server metadata."""

from __future__ import annotations

from urllib.parse import urlsplit

from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views.decorators.clickjacking import xframe_options_deny
from django.views.decorators.csrf import csrf_exempt
from oauth2_provider.compat import login_not_required
from oauth2_provider.views import (
    AuthorizationView,
    OAuthProtectedResourceMetadataView,
    OAuthServerMetadataView,
)

from . import service


def _public_origin(request) -> str:
    from apps.infra.accounts_app.services.api_oauth import public_origin

    return public_origin(request)


@csrf_exempt
@login_not_required
def register(request):
    """POST /oauth/connectors/register (RFC 7591, connectors only)."""
    return service.register(request)


def _unreviewed(application, user) -> bool:
    from apps.infra.accounts_app.services.api_oauth import is_reviewed_client

    return application is not None and not is_reviewed_client(application, user)


@method_decorator(xframe_options_deny, name="dispatch")
class ConnectorAuthorizationView(AuthorizationView):
    """DOT's /oauth/authorize/, with the safeguards on consent.

    * PKCE must use S256 (a missing or ``plain`` method gets no consent form);
    * a client SciTeX has not reviewed (a self-registered connector, or an app
      another member registered) always gets the consent screen (its
      ``approval_prompt=auto`` is ignored), flagged as unreviewed;
    * the screen names the client and the host it sends the person back to;
    * the page cannot be framed (``X-Frame-Options: DENY`` and CSP
      ``frame-ancestors 'none'``).
    """

    template_name = "oauth2_provider/authorize.html"

    def dispatch(self, request, *args, **kwargs):
        response = super().dispatch(request, *args, **kwargs)
        response["Content-Security-Policy"] = "frame-ancestors 'none'"
        return response

    def _pkce_refusal(self, request):
        """An error page unless PKCE is S256, or not required for this client.

        A request carrying a challenge must use S256 (``plain`` and a missing
        method are refused). A request without one is left to the toolkit only
        for a client the validator exempts from PKCE (a confidential
        first-party client in ``OAUTH_PKCE_EXEMPT_CLIENT_IDS``); every other
        client, connectors included, is refused here.
        """
        from oauth2_provider.settings import oauth2_settings

        params = request.GET if request.method == "GET" else request.POST
        if params.get("code_challenge_method") == "S256":
            return None
        if not params.get("code_challenge"):
            validator = oauth2_settings.OAUTH2_VALIDATOR_CLASS()
            if not validator.is_pkce_required(params.get("client_id"), None):
                return None
        return self.render_to_response(
            {
                "error": {
                    "error": "invalid_request",
                    "description": "PKCE code_challenge_method must be S256",
                }
            },
            status=400,
        )

    def post(self, request, *args, **kwargs):
        refusal = self._pkce_refusal(request)
        if refusal is not None:
            return refusal
        return super().post(request, *args, **kwargs)

    def _application(self, request):
        from oauth2_provider.models import get_application_model

        client_id = request.GET.get("client_id") or request.POST.get("client_id")
        if not client_id:
            return None
        return get_application_model().objects.filter(client_id=client_id).first()

    def get(self, request, *args, **kwargs):
        refusal = self._pkce_refusal(request)
        if refusal is not None:
            return refusal
        application = self._application(request)
        if _unreviewed(application, request.user):
            query = request.GET.copy()
            query["approval_prompt"] = "force"
            request.GET = query
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        application = context.get("application")
        redirect_uri = context.get("redirect_uri") or ""
        context["redirect_host"] = urlsplit(redirect_uri).netloc
        context["is_connector"] = _unreviewed(application, self.request.user)
        return context


@method_decorator(login_not_required, name="dispatch")
class ServerMetadataView(OAuthServerMetadataView):
    """RFC 8414 metadata that also names the connector registration endpoint."""

    def get(self, request, *args, **kwargs):
        import json

        response = super().get(request, *args, **kwargs)
        data = json.loads(response.content)
        if service.registration_enabled():
            data["registration_endpoint"] = _public_origin(request) + reverse(
                "oauth-connectors-register"
            )
        else:
            data.pop("registration_endpoint", None)
        # Only S256 is accepted (ConnectorAuthorizationView).
        data["code_challenge_methods_supported"] = ["S256"]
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
