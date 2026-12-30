"""OAuth2 userinfo endpoint for external apps (e.g. orochi).

Returns the authenticated user's profile when called with a valid
OAuth2 Bearer token.
"""

from django.http import JsonResponse
from oauth2_provider.decorators import protected_resource


def _get_user_type(user):
    """Return the authenticated account type exposed to OAuth clients."""
    return "member"


@protected_resource(scopes=["profile", "email"])
def userinfo(request):
    """GET /oauth/userinfo/ — return user profile for OAuth2 token."""
    from .email_addresses import is_verified

    user = request.resource_owner
    if user is None:
        # A token with no user behind it (a client-credentials token, which the
        # server no longer issues, or one created by hand) has no profile.
        response = JsonResponse(
            {
                "error": "invalid_token",
                "error_description": "The access token is not bound to a user.",
            },
            status=401,
        )
        response["WWW-Authenticate"] = 'Bearer error="invalid_token"'
        return response
    return JsonResponse(
        {
            "sub": str(user.id),
            "username": user.username,
            "email": user.email,
            "name": user.get_full_name() or user.username,
            "email_verified": is_verified(user),
            "user_type": _get_user_type(user),
        }
    )
