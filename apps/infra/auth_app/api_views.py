#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Auth JSON endpoints used by the signup and sign-in pages.

The e-mail code endpoints live in :mod:`.otp_api_views` and are re-exported
here so the URLconf keeps one import.
"""

import json
import logging

from django.contrib.auth.models import User
from django.http import JsonResponse
from django.utils.translation import gettext
from django.views.decorators.http import require_http_methods

from apps.infra.project_app.services.failed_answer import (
    UNREADABLE_REQUEST,
    did_not_work,
)

from .otp_api_views import resend_otp_api, verify_email_api  # noqa: F401

logger = logging.getLogger(__name__)


@require_http_methods(["POST"])
def check_username_availability(request):
    """API endpoint to check if a username is available for registration"""
    try:
        data = json.loads(request.body)
        username = data.get("username", "").strip()

        if not username:
            return JsonResponse(
                {"available": False, "error": gettext("Enter a username.")}, status=400
            )

        # Check if username is too short
        if len(username) < 1:
            return JsonResponse(
                {"available": False, "error": gettext("Enter a username.")}
            )

        # Check if username is too long
        if len(username) > 39:
            return JsonResponse(
                {
                    "available": False,
                    "error": gettext("A username can have at most 39 characters."),
                }
            )

        # Reserved usernames (must match forms.py)
        reserved_usernames = [
            "admin",
            "administrator",
            "api",
            "auth",
            "billing",
            "blog",
            "cloud",
            "code",
            "core",
            "dashboard",
            "dev",
            "docs",
            "help",
            "login",
            "logout",
            "project",
            "projects",
            "scholar",
            "signup",
            "static",
            "support",
            "terms",
            "privacy",
            "about",
            "contact",
            "settings",
            "user",
            "users",
            "viz",
            "writer",
            "root",
            "system",
            "scitex",
        ]

        # And every first path segment of the site: a user of that name would
        # have no reachable profile.
        from .validators import get_reserved_usernames

        if username.lower() in {*reserved_usernames, *get_reserved_usernames()}:
            return JsonResponse(
                {"available": False, "error": gettext("This username is reserved.")}
            )

        # Check if username already exists (case-insensitive)
        if User.objects.filter(username__iexact=username).exists():
            return JsonResponse(
                {
                    "available": False,
                    "error": gettext("This username is already taken."),
                }
            )

        # If we get here, username is available
        return JsonResponse(
            {"available": True, "message": gettext("Username is available!")}
        )

    except json.JSONDecodeError:
        return JsonResponse(
            {"available": False, "error": UNREADABLE_REQUEST}, status=400
        )
    except Exception as e:
        logger.error(f"Error checking username availability: {str(e)}")
        return JsonResponse(
            {"available": False, "error": did_not_work()},
            status=500,
        )


@require_http_methods(["POST"])
def check_email_academic(request):
    """API endpoint: is this email from a recognized academic domain?

    Read-only hint for the signup form (academic pricing eligibility).
    Decides nothing about the account; the list is the JP academic list in
    :mod:`apps.infra.auth_app.models` (same checker the registration grant
    path re-exports).
    """
    try:
        data = json.loads(request.body)
        email = (data.get("email") or "").strip()
        if not email or "@" not in email:
            return JsonResponse({"academic": False}, status=200)
        from .mail_domain import suggestion_for
        from .models import is_japanese_academic_email

        return JsonResponse(
            {
                "academic": bool(is_japanese_academic_email(email)),
                # About the domain only, never about an account.
                "suggestion": suggestion_for(email),
            }
        )
    except json.JSONDecodeError:
        return JsonResponse({"academic": False}, status=200)
