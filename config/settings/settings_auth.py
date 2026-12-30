# -*- coding: utf-8 -*-
# File: config/settings/settings_auth.py
"""Authentication and OAuth settings for SciTeX Hub."""

import os
import socket
from datetime import timedelta
from urllib.parse import urlparse

from config.social_apps import orcid_base_domain, with_credential_apps

# ---------------------------------------
# ORCID OAuth (legacy - for profile linking)
# ---------------------------------------
ORCID_CLIENT_ID = os.getenv("SCITEX_HUB_ORCID_CLIENT_ID") or os.getenv(
    "ORCID_CLIENT_ID", ""
)
ORCID_CLIENT_SECRET = os.getenv("SCITEX_HUB_ORCID_CLIENT_SECRET") or os.getenv(
    "ORCID_CLIENT_SECRET", ""
)
ORCID_REDIRECT_URI = os.getenv(
    "ORCID_REDIRECT_URI", "http://localhost:8000/integrations/orcid/callback/"
)

# Google credentials, read here because they are half of the provider
# configuration below (they used to be declared further down, after the
# configuration that now consumes them).
GOOGLE_CLIENT_ID = os.getenv("SCITEX_HUB_GOOGLE_CLIENT_ID") or os.getenv(
    "SCITEX_GOOGLE_CLIENT_ID", ""
)
GOOGLE_CLIENT_SECRET = os.getenv("SCITEX_HUB_GOOGLE_CLIENT_SECRET") or os.getenv(
    "SCITEX_GOOGLE_CLIENT_SECRET", ""
)

# ---------------------------------------
# Credential checks
# ---------------------------------------
AUTHENTICATION_BACKENDS = [
    # First: refuses a credential check while its failure buckets are full
    # (auth_app.login_throttle); it never signs anyone in itself.
    "apps.infra.auth_app.login_throttle.LoginThrottleBackend",
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]

#: Failed sign-in buckets (auth_app.login_throttle.DEFAULTS documents them).
LOGIN_THROTTLE = {
    "window_seconds": int(os.getenv("SCITEX_HUB_LOGIN_THROTTLE_WINDOW_SECONDS", "900")),
    "pair_limit": int(os.getenv("SCITEX_HUB_LOGIN_THROTTLE_PAIR_LIMIT", "5")),
    "account_limit": int(os.getenv("SCITEX_HUB_LOGIN_THROTTLE_ACCOUNT_LIMIT", "50")),
    "ip_limit": int(os.getenv("SCITEX_HUB_LOGIN_THROTTLE_IP_LIMIT", "30")),
}

# ---------------------------------------
# Django-Allauth Settings (Social Login)
# ---------------------------------------
SITE_ID = 1

#: The domain django.contrib.sites hands out for THIS deployment.
#:
#: DERIVED, NOT A SECOND VARIABLE. hub already configures its public address
#: as SCITEX_HUB_SITE_URL (settings_shared.py: SITE_URL), and prod already
#: sets it to https://scitex.ai. Introducing a separate SCITEX_HUB_SITE_DOMAIN
#: would give one fact two sources that can disagree -- and the failure mode of
#: disagreement here is invisible, which is the whole reason this code exists.
#: So the Site domain is the host part of the URL we already have.
#:
#: SITE_ID pins allauth and Django to one Site row, so this value is not
#: decorative: it is the host used to build OAuth callback URLs and the links
#: inside confirmation and password-reset email. A wrong value raises nowhere --
#: it silently produces URLs nobody can reach.
#:
#: EMPTY when SCITEX_HUB_SITE_URL was never set, deliberately. SITE_URL falls
#: back to http://127.0.0.1:8000 for local development, and deriving the Site
#: domain from that fallback is exactly how production came to hold
#: "127.0.0.1:8000". `manage.py sync_site_domain` refuses on empty rather than
#: stamping a development host onto whatever database it is pointed at.
#: Read the ENV VAR rather than settings_shared.SITE_URL on purpose. This
#: module is imported BY settings_shared (settings_shared.py:457), so a bare
#: `SITE_URL` here resolves in this module's own namespace and would be a
#: NameError, and importing it back would be a circular import into a
#: half-initialised module. The env var is the same single source either way.
_SITE_URL = (os.getenv("SCITEX_HUB_SITE_URL", "") or os.getenv("SITE_URL", "")).strip()
SITE_DOMAIN = urlparse(_SITE_URL).netloc.strip() if _SITE_URL else ""

#: The status page that stands outside this Hub, so it answers when the Hub does
#: not. Everybody but administrators is led there from /status/ and
#: /server-status/. scitex.ai has one; another deployment names its own with
#: SCITEX_HUB_STATUS_PAGE_URL, and without one keeps the pages of the Hub.
STATUS_PAGE_URL = os.getenv(
    "SCITEX_HUB_STATUS_PAGE_URL",
    "https://status.scitex.ai/" if SITE_DOMAIN == "scitex.ai" else "",
).strip()

#: Human-readable label for the same Site row. Cosmetic, unlike SITE_DOMAIN.
SITE_NAME = os.getenv("SCITEX_HUB_SITE_NAME", "SciTeX").strip()

ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION = True
# State changes are POST-only: a GET (an <img>, a prefetch, a link in mail)
# must never sign anyone out or in.
ACCOUNT_LOGOUT_ON_GET = False
ACCOUNT_UNIQUE_EMAIL = True
ACCOUNT_LOGIN_METHODS = {"email", "username"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "username*", "password1*", "password2*"]
# An address is proven before allauth signs the account in. The hub's own
# code-based signup records its proof as a verified EmailAddress
# (auth_app.email_addresses), so its users already satisfy this.
ACCOUNT_EMAIL_VERIFICATION = "mandatory"
ACCOUNT_SIGNUP_REDIRECT_URL = "/"
ACCOUNT_LOGOUT_REDIRECT_URL = "/"
ACCOUNT_AUTHENTICATED_LOGIN_REDIRECTS = False

# ---------------------------------------
# Two-factor authentication (allauth.mfa)
# ---------------------------------------
# TOTP, recovery codes and passkeys. Optional for ordinary accounts; staff and
# superusers MUST have the TOTP app, enforced by
# apps/infra/auth_app/mfa_policy.py (enrolment + per-session MFA gate) and
# config/security_headers.AdminAccessMiddleware (the admin refuses a staff
# session that did not complete MFA).
MFA_SUPPORTED_TYPES = ["totp", "recovery_codes", "webauthn"]
# Passkeys (apps/infra/auth_app/passkeys): sign-in without user name and
# password. The device must verify the PERSON (fingerprint, face or screen
# lock) in every ceremony; "a key was present" is never enough.
MFA_PASSKEY_LOGIN_ENABLED = True
MFA_WEBAUTHN_USER_VERIFICATION = "required"
MFA_WEBAUTHN_ALLOW_INSECURE_ORIGIN = False
MFA_ADAPTER = "apps.infra.auth_app.passkeys.adapter.HubMFAAdapter"
MFA_FORMS = {
    "activate_totp": "apps.infra.auth_app.totp_setup.SetupKeyForm",
    "add_webauthn": "apps.infra.auth_app.passkeys.forms.AddPasskeyForm",
    "login_webauthn": "apps.infra.auth_app.passkeys.forms.SignInPasskeyForm",
    "authenticate_webauthn": (
        "apps.infra.auth_app.passkeys.forms.SecondFactorPasskeyForm"
    ),
    "reauthenticate_webauthn": (
        "apps.infra.auth_app.passkeys.forms.ReauthenticatePasskeyForm"
    ),
}
# Two requests per sign-in (challenge, answer), and a class or an office shares
# one address. There is no secret to guess here, so this only bounds load.
MFA_RATE_LIMITS = {"webauthn_login": "60/m/ip"}
# A code changes every 30 seconds, and a person reads it in one app and types it in
# another: the code just before and the one just after count too (RFC 6238, 5.2).
MFA_TOTP_TOLERANCE = 1
# Adding an authenticator app means going to another app and back, in new screens.
# With allauth's 5 minutes the password was asked again in the middle, and the six
# digits had run out by then (walked through on an iPhone, 2026-12-24).
ACCOUNT_REAUTHENTICATION_TIMEOUT = 15 * 60
MFA_TOTP_ISSUER = os.getenv("SCITEX_HUB_SITE_NAME", "SciTeX").strip() or "SciTeX"
# allauth refuses TOTP enrolment while the account has an UNVERIFIED allauth
# EmailAddress row. Hub verifies addresses in its own OTP signup flow
# (auth_app.pending_signup) and an account cannot sign in at all before that,
# so a stale allauth row would only lock a staff member out of enrolment --
# and, with enrolment mandatory, out of the whole site.
MFA_ALLOW_UNVERIFIED_EMAIL = True
# "Trust this browser" would skip the code on later logins; staff must enter it
# every session, so it stays off (allauth's default, stated explicitly).
MFA_TRUST_ENABLED = False

# Social account settings
SOCIALACCOUNT_AUTO_SIGNUP = True
# No implicit sign-in to an existing account by e-mail match. The only path
# that links a social identity to an existing account is the adapter's
# pre_social_login, which requires the address to be verified on BOTH sides.
SOCIALACCOUNT_EMAIL_AUTHENTICATION = False
SOCIALACCOUNT_EMAIL_AUTHENTICATION_AUTO_CONNECT = False
SOCIALACCOUNT_LOGIN_ON_GET = False
SOCIALACCOUNT_QUERY_EMAIL = True

# Provider configuration, plus the app that makes each provider clickable.
#
# THE APP COMES FROM THE CREDENTIALS, HERE, AND NOT ONLY FROM THE DATABASE.
# allauth reads an app from `SocialApp` rows OR from SOCIALACCOUNT_PROVIDERS
# [provider]["APP"]. This deployment's credentials arrive in the environment
# and previously reached allauth only via `manage.py setup_social_auth`, so a
# deployment holding complete credentials still rendered no button (and could
# not log in socially) until someone ran that command. `with_credential_apps`
# attaches the app for every provider whose pair is COMPLETE; an incomplete or
# placeholder pair attaches nothing, because a half-built app turns into an
# HTTP 500 at the token exchange rather than at render time.
# See config/social_apps.py for the rule and tests/apps/auth_app/
# test_social_provider_credentials.py for what it guarantees.
SOCIALACCOUNT_PROVIDERS = with_credential_apps(
    {
        "google": {
            "SCOPE": ["profile", "email"],
            "AUTH_PARAMS": {"access_type": "online"},
            "OAUTH_PKCE_ENABLED": True,
            "FETCH_USERINFO": True,
        },
        "orcid": {
            # ALLOWLISTED, not read straight from the environment. allauth
            # concatenates this value into the authorize URL and into
            # `https://pub.{value}/oauth/token`, which is where the client
            # SECRET is POSTed — so `ORCID_BASE_DOMAIN=attacker.invalid` used to
            # hand the secret to a host we do not own. `orcid_base_domain`
            # accepts only ORCID's two hosts (tolerating the URL/case forms an
            # operator might paste) and RAISES here otherwise: this module must
            # not load with an endpoint it cannot vouch for.
            "BASE_DOMAIN": orcid_base_domain(os.getenv("ORCID_BASE_DOMAIN")),
            "MEMBER_API": False,
        },
    },
    {
        "google": (GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET),
        "orcid": (ORCID_CLIENT_ID, ORCID_CLIENT_SECRET),
    },
)

ACCOUNT_ADAPTER = "apps.infra.auth_app.adapters.SciTexAccountAdapter"
SOCIALACCOUNT_ADAPTER = "apps.infra.auth_app.adapters.SciTexSocialAccountAdapter"

# ---------------------------------------
# Account linking (scitex.ai identity)
# ---------------------------------------
# This instance's name inside the fleet, e.g. "scitex-nas-03" for scitex.ai.
# Several scitex.ai instances share a cards store that synchronises across
# hosts, so a user record has to say which instance minted it — that is what
# the cards-side ``host_at_name`` join key is for.
#
# Defaults to the machine hostname, which is right for a single-instance
# deployment and wrong for nothing: it is a real, distinct value rather than
# a placeholder that silently collides. Set it explicitly in SECRET/.env.*
# when the instance name differs from the hostname.
SCITEX_INSTANCE_NAME = os.getenv("SCITEX_INSTANCE_NAME") or socket.gethostname()


# ---------------------------------------
# OAuth2 Provider (django-oauth-toolkit)
# Allows external apps (e.g. orochi.scitex.ai) to "Sign in with SciTeX"
# ---------------------------------------
def read_oidc_rsa_private_key(environ=None) -> str:
    """Return the PEM of the OpenID Connect id_token signing key, or "".

    The key is read from the file named by ``SCITEX_HUB_OIDC_RSA_PRIVATE_KEY_FILE``
    (the deployment's private secret store mounts it; it is never an inline
    environment value). Unset, or an empty file such as Compose's ``/dev/null``
    default, means no key: OIDC stays off and the discovery documents
    (``/oauth/.well-known/openid-configuration``, ``/oauth/.well-known/jwks.json``)
    are unavailable. A file that is present but unreadable or not an RSA
    private key fails loudly at startup. Key material never appears in errors.
    """
    env = os.environ if environ is None else environ
    path = env.get("SCITEX_HUB_OIDC_RSA_PRIVATE_KEY_FILE", "").strip()
    if not path:
        return ""
    from django.core.exceptions import ImproperlyConfigured

    try:
        with open(path, encoding="utf-8") as fh:
            pem = fh.read().strip()
    except (OSError, UnicodeDecodeError):
        raise ImproperlyConfigured(
            "SCITEX_HUB_OIDC_RSA_PRIVATE_KEY_FILE is not readable"
        ) from None
    if not pem:
        return ""
    from jwcrypto import jwk

    try:
        key = jwk.JWK.from_pem(pem.encode("utf-8"))
    except Exception:
        raise ImproperlyConfigured(
            "SCITEX_HUB_OIDC_RSA_PRIVATE_KEY_FILE does not hold a PEM private key"
        ) from None
    if key.get("kty") != "RSA" or not key.has_private:
        raise ImproperlyConfigured(
            "SCITEX_HUB_OIDC_RSA_PRIVATE_KEY_FILE must hold an RSA private key"
        )
    return pem


_OIDC_RSA_PRIVATE_KEY = read_oidc_rsa_private_key()

OAUTH2_PROVIDER = {
    "SCOPES": {
        "openid": "OpenID Connect",
        "profile": "User profile",
        "email": "Email address",
    },
    "DEFAULT_SCOPES": ["openid", "profile", "email"],
    # SCOPES plus the /api/v1 scopes a remote MCP connector may ask for at
    # consent (the API-key page's choices, without full access).
    "SCOPES_BACKEND_CLASS": "apps.infra.accounts_app.services.api_oauth.ApiScopes",
    # OpenID Connect (id_tokens + discovery documents) is on exactly when a
    # signing key is configured. Without one, django-oauth-toolkit's OIDC
    # views raise ImproperlyConfigured under DEBUG (a 500) and 404 otherwise.
    "OIDC_ENABLED": bool(_OIDC_RSA_PRIVATE_KEY),
    "OIDC_RSA_PRIVATE_KEY": _OIDC_RSA_PRIVATE_KEY,
    # The issuer is this deployment's public address (the one SCITEX_HUB_SITE_URL
    # already names), not whatever scheme/host a proxied request arrives with.
    # Empty -> django-oauth-toolkit derives it from the request (local dev).
    "OIDC_ISS_ENDPOINT": f"{_SITE_URL.rstrip('/')}/oauth" if _SITE_URL else "",
    "OAUTH2_VALIDATOR_CLASS": "apps.infra.auth_app.oauth_validator.SciTexOAuth2Validator",
    "ACCESS_TOKEN_EXPIRE_SECONDS": 3600,
    "REFRESH_TOKEN_EXPIRE_SECONDS": 86400 * 30,
    # Every client sends a PKCE code_challenge (OAuth 2.1). A confidential
    # client still migrating may be listed in
    # SCITEX_HUB_OAUTH_PKCE_EXEMPT_CLIENT_IDS; public clients never are
    # (SciTexOAuth2Validator.is_pkce_required).
    "PKCE_REQUIRED": True,
    # Only the authorization-code grant (and its refresh): the password grant
    # would let an application trade a person's password for a token outside
    # the sign-in form, its throttling and the staff two-factor rule; client
    # credentials yield tokens with no person behind them. Nothing first-party
    # uses either. Policy: apps.infra.auth_app.oauth_policy.
    "OAUTH2_SERVER_CLASS": "apps.infra.auth_app.oauth_policy.authorization_code_server",
    "COMPLIANT_BCP_RFC9700_PASSWORD_GRANT": True,
    "OAUTH2_RESPONSE_TYPES_SUPPORTED": ["code"],
    "OAUTH2_GRANT_TYPES_SUPPORTED": ["authorization_code", "refresh_token"],
    "OIDC_RESPONSE_TYPES_SUPPORTED": ["code"],
    # https redirect URIs, or http on a loopback host only (RFC 8252). "http"
    # stays listed because the toolkit also reads this list when it sends the
    # person back; SciTexOAuth2Validator.validate_redirect_uri and the
    # registration form (auth_app.oauth_urls) refuse http on any other host.
    "ALLOWED_REDIRECT_URI_SCHEMES": ["https", "http"],
    # Every authorization shows the consent screen (the toolkit default, kept
    # explicit). An application cannot skip it: skip_authorization is not on
    # the registration form, and only staff can register applications.
    "REQUEST_APPROVAL_PROMPT": "force",
    # PKCE "plain" is refused (S256 only; RFC 9700 2.1.1). The authorize view
    # (auth_app.oauth_connectors) also refuses a missing method up front.
    "COMPLIANT_BCP_RFC9700_PKCE_METHOD": True,
    # A refresh token used twice revokes the whole token family (RFC 9700).
    "REFRESH_TOKEN_REUSE_PROTECTION": True,
}

#: django-oauth-toolkit's (default) Application model, named so a Hub model can
#: point at it (auth_app.oauth_connectors.ConnectorClient): Django resolves a
#: foreign key to a swappable model through this setting.
OAUTH2_PROVIDER_APPLICATION_MODEL = "oauth2_provider.Application"

#: Remote MCP connectors that register themselves (auth_app.oauth_connectors).
OAUTH_CONNECTORS = {
    "per_ip_per_hour": int(
        os.getenv("SCITEX_HUB_OAUTH_CONNECTORS_PER_IP_PER_HOUR", "10")
    ),
    "global_per_hour": int(
        os.getenv("SCITEX_HUB_OAUTH_CONNECTORS_GLOBAL_PER_HOUR", "200")
    ),
    "unused_days": int(os.getenv("SCITEX_HUB_OAUTH_CONNECTORS_UNUSED_DAYS", "30")),
}

#: Self-registration of remote MCP connectors (/oauth/connectors/register).
#: OFF unless the deployment turns it on.
OAUTH_CONNECTOR_REGISTRATION_ENABLED = os.getenv(
    "SCITEX_HUB_OAUTH_CONNECTOR_REGISTRATION", ""
).strip().lower() in ("1", "true", "yes", "on")

#: CIDRs of the tunnel peer (cloudflared) whose CF-Connecting-IP the connector
#: registration rate limit believes; any other peer is keyed on itself.
OAUTH_CONNECTOR_PROXY_PEERS = tuple(
    cidr.strip()
    for cidr in os.getenv("SCITEX_HUB_OAUTH_CONNECTOR_PROXY_PEERS", "").split(",")
    if cidr.strip()
)

#: OAuth client ids staff reviewed: their tokens act on /api/v1 for any user,
#: and their consent screen carries no "unreviewed" warning.
OAUTH_API_TRUSTED_CLIENT_IDS = frozenset(
    client_id.strip()
    for client_id in os.getenv("SCITEX_HUB_OAUTH_API_TRUSTED_CLIENT_IDS", "").split(",")
    if client_id.strip()
)

OAUTH_PKCE_EXEMPT_CLIENT_IDS = frozenset(
    client_id.strip()
    for client_id in os.getenv("SCITEX_HUB_OAUTH_PKCE_EXEMPT_CLIENT_IDS", "").split(",")
    if client_id.strip()
)


# ---------------------------------------
# JWT Settings
# ---------------------------------------
def get_simple_jwt_settings(secret_key: str) -> dict:
    """Build SIMPLE_JWT settings. Called by settings_shared with SECRET_KEY."""
    return {
        "ACCESS_TOKEN_LIFETIME": timedelta(minutes=60),
        "REFRESH_TOKEN_LIFETIME": timedelta(days=7),
        "ROTATE_REFRESH_TOKENS": True,
        "BLACKLIST_AFTER_ROTATION": True,
        "UPDATE_LAST_LOGIN": True,
        "ALGORITHM": "HS256",
        "SIGNING_KEY": secret_key,
        "AUTH_HEADER_TYPES": ("Bearer",),
        "AUTH_HEADER_NAME": "HTTP_AUTHORIZATION",
        "USER_ID_FIELD": "id",
        "USER_ID_CLAIM": "user_id",
        # A password alone never mints a token for a staff account: staff
        # must pass two-factor authentication (auth_app.mfa_policy).
        "USER_AUTHENTICATION_RULE": (
            "apps.infra.auth_app.mfa_policy.password_token_allowed"
        ),
    }

# Days that login history is kept: the one year of the privacy policy.
LOGIN_HISTORY_DAYS = 365

# EOF
