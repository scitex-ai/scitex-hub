"""
Custom adapters for django-allauth social authentication.

These adapters handle the integration between social login providers
(Google, ORCID) and SciTeX's user system.
"""

import logging
import re

from allauth.account.adapter import DefaultAccountAdapter
from allauth.socialaccount.adapter import DefaultSocialAccountAdapter
from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _

logger = logging.getLogger(__name__)
User = get_user_model()


class SciTexAccountAdapter(DefaultAccountAdapter):
    """
    Custom account adapter for SciTeX.
    Handles standard account operations with SciTeX-specific logic.
    """

    def format_email_subject(self, subject):
        formatted = super().format_email_subject(subject)
        if formatted.startswith("[example.com] "):
            return "[SciTeX Hub] " + formatted.removeprefix("[example.com] ")
        return formatted

    def render_mail(self, template_prefix, email, context, headers=None):
        """Avoid Django's placeholder Site on installations with a public URL."""
        from types import SimpleNamespace
        from urllib.parse import urlsplit

        from django.conf import settings

        site = context.get("current_site")
        public = urlsplit(getattr(settings, "SITE_URL", "") or "")
        if public.hostname and getattr(site, "domain", "") == "example.com":
            context = dict(
                context, current_site=SimpleNamespace(name="SciTeX Hub", domain=public.hostname)
            )
        link = context.get("activate_url")
        if link and public.scheme == "https" and public.hostname:
            target = urlsplit(link)
            if target.scheme == "http" and target.netloc == public.netloc:
                context = dict(context, activate_url=target._replace(scheme="https").geturl())
        return super().render_mail(template_prefix, email, context, headers=headers)

    def get_client_ip(self, request):
        """allauth's own rate limits key on the same client address as ours."""
        from apps.client_ip import get_client_ip

        return get_client_ip(request)

    def get_reauthentication_methods(self, user):
        """allauth's list, with passkeys named as everywhere else in the Hub."""
        methods = super().get_reauthentication_methods(user)
        for method in methods:
            if method["id"] == "mfa_reauthenticate:webauthn":
                method["description"] = _(
                    "Use a passkey (fingerprint, face or screen lock)"
                )
        return methods

    def save_user(self, request, user, form, commit=True):
        """
        Save user with additional SciTeX-specific fields.
        UserProfile is automatically created via signal in models.py.
        """
        user = super().save_user(request, user, form, commit=False)
        if commit:
            user.save()
        return user

    def get_signup_redirect_url(self, request):
        """
        Where a COMPLETED SIGNUP goes next — the same step the email path goes to.

        THE GAP THIS CLOSES (measured through allauth's own flow, not read off
        the source): the email path is OTP-first, and once the code verifies the
        address the verification endpoint publishes the next step with
        ``post_signup_redirect_url(user)``. The social path published nothing of
        the sort — a brand-new Google/ORCID signup fell through to
        ``ACCOUNT_SIGNUP_REDIRECT_URL`` ("/") and was dropped into the product,
        past the card/trial step its account is subject to ever since
        card-required onboarding landed.

        WHY THIS METHOD AND NOT THE SOCIAL ADAPTER'S. allauth 65 calls
        ``get_signup_redirect_url`` on the ACCOUNT adapter (from ``post_login``,
        via ``account.utils.get_login_redirect_url``) with ``signup=True``; the
        ``get_login_redirect_url`` that used to sit on ``SciTexSocialAccountAdapter``
        was never called by allauth at all, so the social redirect was governed
        by a default nobody had chosen. Only SIGNUP is redirected here: an
        existing account signing in takes the ``signup=False`` branch and keeps
        the ordinary login target.

        WHY IT CALLS THE FUNCTION RATHER THAN THE URL. One source, two callers —
        the email publisher and this hook. Repeating the route here would let
        the two drift the moment the funnel target moves (it is moving right now:
        PR #934 takes it from the billing page to a dedicated payment step), and
        the drift would be silent. Tests assert equality with that function, not
        with a literal.

        NOTE: this method is only reached when allauth has NO redirect of its own
        to use — see ``post_login`` below, which is what makes that true for a new
        account even when a ``next`` was carried.
        """
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            from apps.infra.public_app.services.billing_provider import (
                post_signup_redirect_url,
            )

            return post_signup_redirect_url(user)
        return super().get_signup_redirect_url(request)

    def post_login(
        self,
        request,
        user,
        *,
        email_verification,
        signal_kwargs,
        email,
        signup,
        redirect_url,
    ):
        """
        A NEW account's landing is the FUNNEL's decision — not the visitor's.

        FOUND BY REVIEW, and it defeated the hook above completely. allauth
        resolves the post-login target in ``account.utils.get_login_redirect_url``
        as: explicit ``url`` first, then the request's validated ``next``, and
        ONLY THEN ``get_signup_redirect_url``. The social flow hands the first
        one in — ``complete_social_signup`` passes
        ``sociallogin.get_redirect_url(request)``, which is ``state["next"]`` —
        so a brand-new account carrying ``?next=/bypass-target/`` was redirected
        to ``/bypass-target/`` and never consulted the funnel at all. Measured
        with a real new-account Google probe: ``/bypass-target/`` won, past the
        step every new account is subject to.

        External values never reach the state (``state_from_request`` validates
        with ``is_safe_url``), so the hole was LOCAL paths — which is the
        dangerous shape, because a local path can be any app route.

        So for ``signup=True`` the caller-supplied target is dropped, and the
        decision falls through to ``get_signup_redirect_url``. ``next`` remains
        what it is for: a RETURNING user's destination, untouched here and
        asserted in the tests (``signup=False``).
        """
        if signup:
            redirect_url = None
        return super().post_login(
            request,
            user,
            email_verification=email_verification,
            signal_kwargs=signal_kwargs,
            email=email,
            signup=signup,
            redirect_url=redirect_url,
        )


class SciTexSocialAccountAdapter(DefaultSocialAccountAdapter):
    """
    Custom social account adapter for SciTeX.
    Handles social login (Google, ORCID) with proper username generation
    and integration with SciTeX's user system.
    """

    def list_apps(self, request, provider=None, client_id=None):
        """
        The apps allauth may serve, with SETTINGS AUTHORITATIVE over leftover rows.

        ``DefaultSocialAccountAdapter.list_apps`` blends database ``SocialApp``
        rows with the apps declared in ``SOCIALACCOUNT_PROVIDERS[provider]["APP"]``
        (which this deployment now builds from its credential settings). The two
        sources COLLIDE for any operator who ever ran ``manage.py
        setup_social_auth``: that command writes a row for the same credentials
        the settings now declare. ``get_app`` refuses when more than one app is
        visible for a provider (``MultipleObjectsReturned``), and the login view
        turns that into an HTTP 500 — so the button the pages just started
        offering would be the broken one, which is the exact defect
        ``test_social_login_buttons.py`` exists to prevent.

        So: for a provider the settings declare an app for, the settings win and
        the database row is an artefact rather than a rival. Providers the
        settings declare nothing for keep their database rows untouched, so a
        deployment configured ONLY through the database (the previous path) is
        unaffected. A settings-built app is an unsaved ``SocialApp``
        (``pk is None``) — that is the marker used here, and it is the same
        object the provider is handed.
        """
        apps = super().list_apps(request, provider=provider, client_id=client_id)
        from_settings = {app.provider for app in apps if app.pk is None}
        if not from_settings:
            return apps
        return [
            app for app in apps if app.pk is None or app.provider not in from_settings
        ]

    def get_app(self, request, provider, client_id=None):
        """A provider this deployment has no credentials for is not found (404).

        The sign-in page offers no button for it; its address still exists.
        """
        from allauth.socialaccount.models import SocialApp
        from django.http import Http404

        try:
            return super().get_app(request, provider=provider, client_id=client_id)
        except SocialApp.DoesNotExist as exc:
            raise Http404(f"Sign-in with {provider} is not set up") from exc

    def populate_user(self, request, sociallogin, data):
        """
        Populate user instance with data from social provider.
        Called when creating a new user from social login.
        """
        user = super().populate_user(request, sociallogin, data)

        # Extract provider-specific data
        provider = sociallogin.account.provider

        if provider == "google":
            # Google provides email, first_name, last_name
            user.email = data.get("email", "")
            user.first_name = data.get("first_name", "")
            user.last_name = data.get("last_name", "")

        elif provider == "orcid":
            # ORCID provides orcid, name, given_name, family_name
            user.first_name = data.get("given_name", "")
            user.last_name = data.get("family_name", "")
            # ORCID might not provide email
            user.email = data.get("email", "")

        # Generate unique username if not set
        if not user.username:
            user.username = self._generate_unique_username(user, data, provider)

        return user

    def _generate_unique_username(self, user, data, provider):
        """
        Generate a unique username from social account data.

        Priority:
        1. Use email prefix (before @)
        2. Use first_name + last_name
        3. Use provider + uid

        All usernames are sanitized and made unique.
        """
        # Try email-based username first
        email = data.get("email") or user.email
        if email and "@" in email:
            base_username = email.split("@")[0]
        elif user.first_name or user.last_name:
            # Combine name parts
            name_parts = [p for p in [user.first_name, user.last_name] if p]
            base_username = "_".join(name_parts).lower()
        else:
            # Fallback to provider + partial uid
            base_username = f"{provider}_user"

        # Sanitize: only alphanumeric and underscores, max 30 chars
        base_username = re.sub(r"[^a-zA-Z0-9_]", "_", base_username)
        base_username = re.sub(
            r"_+", "_", base_username
        )  # collapse multiple underscores
        base_username = base_username.strip("_")[:25]  # leave room for suffix

        if not base_username:
            base_username = "user"

        # Make unique: no person's, no page's, and no account's on the Git server
        from apps.infra.gitea_app.services.own_account import name_is_taken

        from .validators import get_reserved_usernames

        reserved = get_reserved_usernames()
        username = base_username
        counter = 1
        while (
            User.objects.filter(username__iexact=username).exists()
            or username.lower() in reserved
            or name_is_taken(username)
        ):
            username = f"{base_username}_{counter}"
            counter += 1
            if counter > 1000:
                # Safety valve - use random suffix
                import uuid

                username = f"{base_username}_{uuid.uuid4().hex[:6]}"
                break

        return username.lower()

    def pre_social_login(self, request, sociallogin):
        """
        Called before social login completes.
        Auto-connect this social account to an existing user with the same
        address — but ONLY when the provider VERIFIED that address.

        SECURITY (this is the whole reason the method is not two lines).
        Auto-connecting on a bare address match is account takeover: the
        address in a provider payload is only a claim, and a provider willing
        to assert an address it never checked lets its holder sign straight
        into the existing SciTeX account that uses it. The previous version
        read ``extra_data["email"]`` and connected on ``email__iexact`` with
        no verification check at all, which is exactly that hole — and it is
        reachable by anyone on the public site.

        So the gate is the provider's own verification claim, read through
        the three-valued verdict in
        :mod:`apps.infra.auth_app.account_linking.verification`. Anything but
        ``verified`` declines to connect and lets allauth take its normal
        path (which asks the user to prove the address instead of assuming
        it). Fail-closed: "cannot tell" never connects.
        """
        # If user is already logged in, connect the social account
        if request.user.is_authenticated:
            return

        from apps.infra.auth_app.account_linking.verification import (
            verified_email_of,
        )

        verdict = verified_email_of(sociallogin)
        if not verdict.is_account_key:
            if verdict.email:
                logger.warning(
                    "Refusing to auto-connect %s account to an existing user "
                    "on address %s: provider verification is %r (source=%s). "
                    "Auto-connecting an unverified address would be account "
                    "takeover; the user must verify it instead.",
                    sociallogin.account.provider,
                    verdict.email,
                    verdict.status,
                    verdict.source,
                )
            return

        email = verdict.email
        try:
            existing_user = User.objects.get(email__iexact=email)
        except User.DoesNotExist:
            return
        except User.MultipleObjectsReturned:
            # Multiple users with same email - don't auto-connect
            logger.warning(
                f"Multiple users found with email {email}, not auto-connecting"
            )
            return

        # BOTH SIDES must have proven the address. A provider-verified claim
        # says nothing about who created the LOCAL account: anyone can sign
        # up with someone else's address and wait, and connecting would hand
        # that account (and its password) the victim's identity. An
        # unverified local account is left alone; allauth then refuses the
        # duplicate address and the owner signs in and connects explicitly.
        from apps.infra.auth_app.email_addresses import is_verified

        # An UNFINISHED sign-up is nobody's account yet, and the provider has
        # just proven who reads this mailbox. It makes way, and allauth creates
        # the account of the owner, under the name that was chosen.
        if not existing_user.is_active:
            from apps.infra.auth_app.signup_address import make_way_for_owner

            username = make_way_for_owner(existing_user, email)
            if username:
                sociallogin.user.username = username
                return

        if not is_verified(existing_user, email):
            logger.warning(
                "Refusing to auto-connect %s account to user %s: the local "
                "address is not verified.",
                sociallogin.account.provider,
                existing_user.username,
            )
            return

        sociallogin.connect(request, existing_user)
        logger.info(
            "Connected %s account to existing user %s on a provider-VERIFIED address",
            sociallogin.account.provider,
            existing_user.username,
        )

    def save_user(self, request, sociallogin, form=None):
        """
        Save user from social login.
        UserProfile is automatically created via signal.

        PR #934 review, blocker 7: a provider-verified social signup is the
        SAME funnel as an email one and must enter it. Google/ORCID signups used
        to be created, logged in, redirected to "/" and never recorded as
        owing a payment method — so the product gate could not see them and
        they walked past the payment step entirely. ``begin_social_signup``
        writes exactly the authority row the OTP path writes, so both doors
        converge on one gate.
        """
        user = super().save_user(request, sociallogin, form)

        provider = sociallogin.account.provider
        # allauth calls save_user only while CREATING the local account, so this
        # is a new signup, not an existing user connecting another identity.
        # The call is idempotent regardless (get_or_create on the authority).
        from apps.infra.auth_app.onboarding import begin_social_signup

        begin_social_signup(user, provider)

        # Log successful social signup
        logger.info(
            f"New user signed up via {provider}: {user.username} ({user.email})"
        )

        return user

    # NOTE — conflict resolved at the current-base merge of develop (#941) into
    # this branch. Two things are both true and are kept together here:
    #
    # (1) develop's finding: ``get_login_redirect_url`` is an ACCOUNT-adapter
    #     hook. allauth 65 reaches it through ``account.utils.get_login_redirect_url``
    #     (which asks ``allauth.account.adapter.get_adapter()``), and
    #     ``DefaultSocialAccountAdapter`` derives from
    #     ``allauth.core.internal.adapter.BaseAdapter`` — NOT from the account
    #     adapter — so a copy on this class has no call site inside allauth. The
    #     behaviour therefore lives where allauth actually looks:
    #     ``SciTexAccountAdapter.get_signup_redirect_url`` (a NEW signup
    #     converges on the funnel step) and the account ``get_login_redirect_url``
    #     (existing-account logins keep the ordinary target). develop removed
    #     this method and left that note; the note is kept rather than dropped,
    #     because the next person looking for "the social redirect" will look
    #     for this name.
    #
    # (2) this branch's reviewed surface: the method below is called DIRECTLY
    #     (not through allauth) by the reviewed funnel tests in
    #     tests/apps/accounts_app/test_funnel_product_gate_e2e.py, and it
    #     delegates to the same authority as the develop hooks —
    #     ``onboarding.next_url``, which
    #     ``public_app.services.billing_provider.post_signup_redirect_url`` also
    #     wraps. Keeping it therefore adds no second policy: both doors still
    #     answer from one authority.
    #
    # No behaviour is taken from either side that the other side did not have.
    def get_login_redirect_url(self, request):
        """
        Return the URL to redirect to after successful social login.

        PR #934 review, blocker 7: this returned ``LOGIN_REDIRECT_URL`` ("/")
        unconditionally, which is how a social account reached the product
        without ever seeing the payment step. It now asks the same authority the
        OTP handler asks, so "where does this account go next?" has ONE answer
        for both doors — and an account that is not in the funnel still gets the
        ordinary post-login destination.

        See the note above: allauth itself no longer reaches this name (develop
        #941 moved the hook to the account adapter); this method is retained as
        the reviewed surface its tests call directly.
        """
        from apps.infra.auth_app.onboarding import next_url

        return next_url(request.user)
