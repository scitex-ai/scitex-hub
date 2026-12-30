"""The Hub's versions of some allauth.mfa pages, mounted ahead of allauth's.

Same paths and names as in ``allauth.mfa.urls``, so allauth's own redirects
and ``reverse()`` calls reach them; every other page stays allauth's.
"""

from django.urls import path

from . import views

urlpatterns = [
    path("", views.settings_section, name="mfa_index"),
    path("webauthn/", views.settings_section, name="mfa_list_webauthn"),
    path("webauthn/add/", views.AddPasskeyView.as_view(), name="mfa_add_webauthn"),
    path(
        "webauthn/login/",
        views.SignInPasskeyView.as_view(),
        name="mfa_login_webauthn",
    ),
    path(
        "webauthn/reauthenticate/",
        views.ReauthenticatePasskeyView.as_view(),
        name="mfa_reauthenticate_webauthn",
    ),
]
