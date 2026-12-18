"""django-oauth-toolkit's URLs, with application management for staff only.

Mounted at ``/oauth/`` in place of ``oauth2_provider.urls`` and under the same
``oauth2_provider`` namespace, so every ``{% url 'oauth2_provider:...' %}``
keeps resolving. Unchanged: authorize, token, revoke, introspect, the device
and discovery endpoints, and ``authorized_tokens/`` (where every person
revokes the access they granted). Changed: ``applications/`` (list, register,
detail, update, delete) answers 404 to anyone who is not staff, and its forms
offer only the authorization-code grant and refuse a redirect URI that
:func:`apps.infra.auth_app.oauth_policy.redirect_uri_allowed` refuses.
"""

from __future__ import annotations

from functools import wraps

from django.core.exceptions import ValidationError
from django.http import Http404
from django.urls import path
from oauth2_provider import urls as dot_urls
from oauth2_provider import views as dot_views

from .oauth_policy import redirect_uri_allowed

app_name = "oauth2_provider"


def staff_only(view):
    """404 for anyone but an active staff member (like the admin)."""

    @wraps(view)
    def wrapped(request, *args, **kwargs):
        user = request.user
        if not (user.is_authenticated and user.is_active and user.is_staff):
            raise Http404
        return view(request, *args, **kwargs)

    return wrapped


class _PolicyFormMixin:
    """Only the authorization-code grant; redirect URIs per the policy."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields.get("authorization_grant_type")
        if field is not None:
            code = self._meta.model.GRANT_AUTHORIZATION_CODE
            field.choices = [c for c in field.choices if c[0] == code]
            field.initial = code

    def clean_authorization_grant_type(self):
        grant = self.cleaned_data.get("authorization_grant_type")
        if grant != self._meta.model.GRANT_AUTHORIZATION_CODE:
            raise ValidationError("Only the authorization-code grant is allowed.")
        return grant

    def clean_redirect_uris(self):
        uris = self.cleaned_data.get("redirect_uris") or ""
        refused = [uri for uri in uris.split() if not redirect_uri_allowed(uri)]
        if refused:
            raise ValidationError(
                "Redirect URIs must use https; http is allowed only for "
                "localhost or 127.0.0.1. Not allowed: %(uris)s",
                params={"uris": ", ".join(refused)},
            )
        return uris


def _policy_form(form_class):
    return type(form_class.__name__, (_PolicyFormMixin, form_class), {})


class ApplicationRegistration(dot_views.ApplicationRegistration):
    def get_form_class(self):
        return _policy_form(super().get_form_class())


class ApplicationUpdate(dot_views.ApplicationUpdate):
    def get_form_class(self):
        return _policy_form(super().get_form_class())


application_urlpatterns = [
    path(
        "applications/",
        staff_only(dot_views.ApplicationList.as_view()),
        name="list",
    ),
    path(
        "applications/register/",
        staff_only(ApplicationRegistration.as_view()),
        name="register",
    ),
    path(
        "applications/<slug:pk>/",
        staff_only(dot_views.ApplicationDetail.as_view()),
        name="detail",
    ),
    path(
        "applications/<slug:pk>/delete/",
        staff_only(dot_views.ApplicationDelete.as_view()),
        name="delete",
    ),
    path(
        "applications/<slug:pk>/update/",
        staff_only(ApplicationUpdate.as_view()),
        name="update",
    ),
]

_APPLICATION_NAMES = {pattern.name for pattern in application_urlpatterns}

urlpatterns = (
    dot_urls.metadata_urlpatterns
    + dot_urls.base_urlpatterns
    + application_urlpatterns
    + [p for p in dot_urls.management_urlpatterns if p.name not in _APPLICATION_NAMES]
    + dot_urls.oidc_urlpatterns
    + dot_urls.dcr_urlpatterns
)
