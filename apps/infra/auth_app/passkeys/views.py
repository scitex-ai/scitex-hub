"""Where allauth's passkey steps start and end in the Hub's own pages."""

from __future__ import annotations

from urllib.parse import urlencode

from allauth.account.adapter import get_adapter as get_account_adapter
from allauth.account.app_settings import EmailVerificationMethod
from allauth.account.models import Login
from allauth.mfa.webauthn import views as allauth_views
from allauth.mfa.webauthn.internal import auth, flows
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from ..email_addresses import prompt_verification
from ..mfa_policy import has_mfa, session_completed_mfa
from ..onboarding import resolve_post_login_url


def settings_section(request):
    """Passkeys, authenticator app and recovery codes live in the settings."""
    return redirect(f"{reverse('accounts_app:profile_edit')}#sign-in-security")


def _show_errors(request, form) -> None:
    for message in form.errors.get("credential", []):
        get_account_adapter().add_message(request, messages.ERROR, message=message)


class AddPasskeyView(allauth_views.AddWebAuthnView):
    """Create a passkey (allauth asks for a recent sign-in first)."""

    def dispatch(self, request, *args, **kwargs):
        # A passkey signs in on its own. An account that has a second factor
        # must therefore have shown it in this session, not only a password.
        user = request.user
        if (
            user.is_authenticated
            and has_mfa(user)
            and not session_completed_mfa(request, user)
        ):
            query = urlencode({"next": request.path})
            return redirect(f"{reverse('mfa_reauthenticate')}?{query}")
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs) -> dict:
        # Skips allauth's own version, which starts the ceremony for a key
        # that needs a user name; one that signs in alone is asked for here.
        context = super(allauth_views.AddWebAuthnView, self).get_context_data(**kwargs)
        context["js_data"] = {
            "creation_options": auth.begin_registration(
                self.request.user, passwordless=True
            )
        }
        return context


class SignInPasskeyView(allauth_views.LoginWebAuthnView):
    """The "Sign in with a passkey" button of the Hub's sign-in page.

    Same landing, "remember me" and address prompt as the password form
    (``views.authentication.login_view``).
    """

    def form_invalid(self, form):
        _show_errors(self.request, form)
        target = reverse("auth_app:signin")
        next_url = self.request.POST.get("next", "")
        if url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={self.request.get_host()},
            require_https=self.request.is_secure(),
        ):
            target = f"{target}?{urlencode({'next': next_url})}"
        return redirect(target)

    def form_valid(self, form):
        request = self.request
        authenticator = form.cleaned_data["credential"]
        user = authenticator.user
        if request.user.is_authenticated:
            # Nothing of the previous session carries over.
            logout(request)
        remember = request.POST.get("remember_me")
        request.session.set_expiry(settings.REMEMBER_ME_SESSION_AGE if remember else 0)
        # Asks an old account to confirm its address, never refuses it: the
        # same rule as mfa_policy.begin_login.
        prompt_verification(request, user)
        login = Login(
            user=user,
            email_verification=EmailVerificationMethod.OPTIONAL,
            redirect_url=resolve_post_login_url(
                user, request.POST.get("next"), request
            ),
        )
        return flows.perform_passwordless_login(request, authenticator, login)


class ReauthenticatePasskeyView(allauth_views.ReauthenticateWebAuthnView):
    def form_invalid(self, form):
        _show_errors(self.request, form)
        return redirect(self.passthrough_next_url(self.request.path))
