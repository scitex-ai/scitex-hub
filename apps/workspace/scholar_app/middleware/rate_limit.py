#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: /home/ywatanabe/proj/scitex-hub/apps/scholar_app/middleware/rate_limit.py
"""
Rate limiting utilities for Scholar API endpoints.

Provides sliding window rate limiting with Redis or in-memory fallback.
"""

import logging
import math
import time
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render
from django.utils.translation import gettext as _

from apps.client_ip import get_client_ip  # noqa: F401  (re-exported for callers)

logger = logging.getLogger(__name__)

# The values live in ONE place, config/settings/quotas.py ABUSE_LIMITS
# (env-overridable). Default rate limits by tier: anonymous 30/min,
# authenticated 100/min, API key 500 / 2000 per minute.
from config.settings.quotas import ABUSE_LIMITS  # noqa: E402

RATE_LIMITS = ABUSE_LIMITS["tiers"]

# Endpoint-specific limits (override the tier limits). account_token_mint
# (POST /api/me/token/) is password-gated and tight because every miss costs a
# bcrypt round; the view layers a second per-username counter. api_me is a
# key-validity oracle, so it gets a bounded bucket; api_header_search is one
# request per debounced keystroke.
ENDPOINT_LIMITS = ABUSE_LIMITS["endpoints"]


def get_rate_limit_key(request, endpoint_name=None):
    """Generate a unique cache key for rate limiting."""
    # Priority: API key > authenticated user > IP
    if hasattr(request, "api_key") and request.api_key:
        identifier = f"apikey:{request.api_key.id}"
    elif request.user.is_authenticated:
        identifier = f"user:{request.user.id}"
    else:
        identifier = f"ip:{get_client_ip(request)}"

    prefix = f"ratelimit:{endpoint_name}:" if endpoint_name else "ratelimit:global:"
    return f"{prefix}{identifier}"


def get_user_tier(request):
    """Determine the user's rate limit tier."""
    if hasattr(request, "api_key") and request.api_key:
        # Check API key scopes for premium
        if "premium" in request.api_key.scopes or "*" in request.api_key.scopes:
            return "api_key_premium"
        return "api_key_basic"
    elif request.user.is_authenticated:
        return "authenticated"
    return "anonymous"


def check_rate_limit(request, endpoint_name=None):
    """
    Check if the request is within rate limits.

    Returns:
        tuple: (is_allowed, remaining, reset_time, limit)
    """
    tier = get_user_tier(request)
    cache_key = get_rate_limit_key(request, endpoint_name)

    # Get limit configuration
    if endpoint_name and endpoint_name in ENDPOINT_LIMITS:
        config = ENDPOINT_LIMITS[endpoint_name]
    else:
        config = RATE_LIMITS.get(tier, RATE_LIMITS["anonymous"])

    limit = config["requests"]
    window = config["window"]

    # Get current window data
    now = time.time()
    window_start = now - window

    # Get or create the sliding window data
    window_data = cache.get(cache_key, [])

    # Filter to only requests within the current window
    window_data = [ts for ts in window_data if ts > window_start]

    # Check if within limit
    current_count = len(window_data)
    is_allowed = current_count < limit

    if is_allowed:
        # Add current request timestamp
        window_data.append(now)
        cache.set(cache_key, window_data, timeout=window + 10)

    # Calculate remaining and reset time
    remaining = max(0, limit - len(window_data))
    # A place is free again when the oldest request leaves the window.
    reset_time = math.ceil(min(window_data, default=now) + window)

    return is_allowed, remaining, reset_time, limit


def refused_to_a_visitor(request, seconds):
    """The answer over the limit on a page people open: a page or, for the
    page's own requests, JSON; both say when to try again."""
    message = _(
        "Too many requests came from your network in a short time. "
        "Please try again in %(seconds)s seconds."
    ) % {"seconds": seconds}
    if "text/html" in request.headers.get("Accept", ""):
        return render(request, "429.html", {"message": message}, status=429)
    return JsonResponse(
        {"success": False, "error": message, "retry_after": seconds}, status=429
    )


def rate_limit(endpoint_name=None, refused=None):
    """
    Decorator to apply rate limiting to a view.

    ``refused(request, seconds)`` makes the answer to a request over the limit;
    without it, that is the JSON error of the API.

    Usage:
        @rate_limit("api_search_unified")
        def my_view(request):
            ...
    """

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            is_allowed, remaining, reset_time, limit = check_rate_limit(
                request, endpoint_name
            )

            if not is_allowed:
                wait = max(1, reset_time - int(time.time()))
                if refused is not None:
                    response = refused(request, wait)
                else:
                    response = JsonResponse(
                        {
                            "success": False,
                            "error": "Rate limit exceeded",
                            "detail": f"Too many requests. Limit: {limit}/minute",
                            "retry_after": wait,
                        },
                        status=429,
                    )
                response["X-RateLimit-Limit"] = str(limit)
                response["X-RateLimit-Remaining"] = "0"
                response["X-RateLimit-Reset"] = str(reset_time)
                response["Retry-After"] = str(wait)
                return response

            # Execute the view
            response = view_func(request, *args, **kwargs)

            # Add rate limit headers to successful responses
            if hasattr(response, "__setitem__"):
                response["X-RateLimit-Limit"] = str(limit)
                response["X-RateLimit-Remaining"] = str(remaining)
                response["X-RateLimit-Reset"] = str(reset_time)

            return response

        return wrapper

    return decorator


def rate_limit_status(request, endpoint_name=None):
    """Get current rate limit status for a request."""
    is_allowed, remaining, reset_time, limit = check_rate_limit(request, endpoint_name)
    return {
        "limit": limit,
        "remaining": remaining,
        "reset": reset_time,
        "tier": get_user_tier(request),
    }


# EOF
