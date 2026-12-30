"""API key management views."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.translation import gettext

from apps.infra.accounts_app.models import APIKey, APIKeyLimitReached
from apps.infra.accounts_app.services.api_key_scope_choices import (
    UnknownScopes,
    access_choices,
    access_label,
    chosen_scopes,
    scope_groups,
)
from apps.infra.accounts_app.services.api_scopes import DEFAULT_SCOPES


def handle_create_api_key(request):
    """Create a key; return its full value, or ``None`` on a form error.

    The value is never stored: the caller renders it in this response only.
    """
    name = request.POST.get("name", "").strip()
    access = request.POST.get("access", "").strip()

    if not name:
        messages.error(request, gettext("API key name is required"))
        return None

    # The allowlist is the page's own choice list (one source: the admitted
    # operation catalogue), so a crafted POST cannot add a scope the page
    # would not offer this user, staff-only ones included.
    try:
        scopes = chosen_scopes(request.user, access, request.POST.getlist("scopes"))
    except UnknownScopes as unknown:
        messages.error(
            request,
            gettext("Unknown scope(s): %(scopes)s") % {"scopes": unknown},
        )
        return None
    if access and not scopes:
        messages.error(request, gettext("Choose at least one permission."))
        return None

    try:
        _api_key_obj, full_key = APIKey.create_key(
            user=request.user,
            name=name,
            # API-A005: a key nobody scoped reads, and writes nothing.
            scopes=scopes or list(DEFAULT_SCOPES),
        )
    except APIKeyLimitReached:
        messages.error(request, APIKey.limit_message(request.user))
        return None
    messages.success(
        request, gettext('API key "%(name)s" created successfully!') % {"name": name}
    )
    return full_key


def handle_delete_api_key(request):
    """Handle API key deletion."""
    key_id = request.POST.get("key_id")
    try:
        api_key = APIKey.objects.get(id=key_id, user=request.user)
        key_name = api_key.name
        api_key.delete()
        messages.success(
            request,
            gettext('API key "%(name)s" deleted. It no longer works.')
            % {"name": key_name},
            extra_tags="sticky",  # other success messages are not shown
        )
        return True
    except APIKey.DoesNotExist:
        messages.error(request, gettext("API key not found"))
        return False


def handle_toggle_api_key(request):
    """Handle API key activation/deactivation."""
    key_id = request.POST.get("key_id")
    try:
        api_key = APIKey.objects.get(id=key_id, user=request.user)
        api_key.is_active = not api_key.is_active
        api_key.save()
        text = (
            gettext('API key "%(name)s" activated')
            if api_key.is_active
            else gettext('API key "%(name)s" deactivated')
        )
        messages.success(request, text % {"name": api_key.name}, extra_tags="sticky")
        return True
    except APIKey.DoesNotExist:
        messages.error(request, gettext("API key not found"))
        return False


@login_required
def api_keys(request):
    """API key management page."""
    user_api_keys = APIKey.objects.filter(user=request.user).select_related("user")

    new_api_key = new_api_key_name = None
    if request.method == "POST":
        action = request.POST.get("action")

        if action == "create":
            new_api_key = handle_create_api_key(request)
            new_api_key_name = request.POST.get("name", "").strip()
        elif action == "delete":
            handle_delete_api_key(request)
        elif action == "toggle":
            handle_toggle_api_key(request)

        if new_api_key is None:
            return redirect("accounts_app:api_keys")

    for key in user_api_keys:
        key.access_label = access_label(request.user, key.scopes)
    context = {
        "api_keys": user_api_keys,
        # Shown exactly once: rendered into this POST response and kept
        # nowhere else (not the session, not a cache, not a log).
        "new_api_key": new_api_key,
        "new_api_key_name": new_api_key_name,
        "access_choices": access_choices(request.user),
        "scope_groups": scope_groups(request.user),
        # The hosted MCP endpoint of THIS deployment for user keys
        # (scitex-sdk's /api/v1/mcp, config/urls.py), so dev, staging and
        # self-hosted hubs show their own address.
        "mcp_url": request.build_absolute_uri(reverse("api-mcp-few")),
    }
    response = render(request, "accounts_app/api_keys.html", context)
    if new_api_key is not None:
        # The page carries a live credential: no browser or proxy cache.
        response["Cache-Control"] = "no-store"
    return response
