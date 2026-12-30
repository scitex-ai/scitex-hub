#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: /home/ywatanabe/proj/scitex-hub/apps/scholar_app/api_auth.py

"""
API Authentication utilities for Scholar app

Provides authentication via API keys for programmatic access.
"""

from functools import wraps

from django.http import JsonResponse
from django.utils import timezone

from apps.client_ip import get_client_ip
from apps.infra.accounts_app.auth import resolve_api_key


def require_api_key(scopes=None):
    """
    Decorator to require API key authentication.

    Usage:
        @require_api_key(scopes=['scholar:write'])
        def my_view(request):
            # request.api_user will be available
            pass

    Args:
        scopes: List of required scopes (optional)
    """

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            # Check for API key in Authorization header
            auth_header = request.headers.get("Authorization", "")

            if not auth_header:
                return JsonResponse(
                    {
                        "success": False,
                        "error": "Missing Authorization header",
                        "detail": 'Include "Authorization: Bearer YOUR_API_KEY" header',
                    },
                    status=401,
                )

            # Extract token
            if not auth_header.startswith("Bearer "):
                return JsonResponse(
                    {
                        "success": False,
                        "error": "Invalid Authorization header format",
                        "detail": 'Use "Bearer YOUR_API_KEY" format',
                    },
                    status=401,
                )

            token = auth_header[7:]  # Remove "Bearer " prefix

            # Validate token format
            if not token.startswith("scitex_"):
                return JsonResponse(
                    {
                        "success": False,
                        "error": "Invalid API key format",
                        "detail": 'API key must start with "scitex_"',
                    },
                    status=401,
                )

            # Find and verify API key through the Hub's one validator
            # (failures are counted per client address and logged).
            api_key, reason = resolve_api_key(token, get_client_ip(request))
            if api_key is None:
                return JsonResponse(
                    {
                        "success": False,
                        "error": "Invalid API key",
                        "detail": f"API key {reason}",
                    },
                    status=401,
                )

            # Check scopes if required
            if scopes:
                for scope in scopes:
                    if not api_key.has_scope(scope):
                        return JsonResponse(
                            {
                                "success": False,
                                "error": "Insufficient permissions",
                                "detail": f"Required scope: {scope}",
                            },
                            status=403,
                        )

            # Update last used timestamp
            api_key.last_used_at = timezone.now()
            api_key.save(update_fields=["last_used_at"])

            # Attach user to request
            request.api_user = api_key.user
            request.api_key = api_key

            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator


def api_key_optional(view_func):
    """
    Decorator that accepts both API key and session authentication.
    If API key is provided, uses that. Otherwise falls back to session auth.
    """

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        # Try API key first
        auth_header = request.headers.get("Authorization", "")

        if auth_header and auth_header.startswith("Bearer "):
            token = auth_header[7:]

            if token.startswith("scitex_"):
                api_key, _reason = resolve_api_key(token, get_client_ip(request))
                if api_key is not None:
                    # Update last used
                    api_key.last_used_at = timezone.now()
                    api_key.save(update_fields=["last_used_at"])

                    # Use API key user
                    request.api_user = api_key.user
                    request.api_key = api_key
                # Otherwise fall back to session auth.

        # If no API key or invalid, use regular authentication
        # (handled by view logic)
        return view_func(request, *args, **kwargs)

    return wrapper


# EOF
