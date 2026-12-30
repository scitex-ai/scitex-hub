"""Anonymous public metadata endpoint; no auth/session/model or user state access."""

from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .services.landing_github_live import bootstrap_counts, cached_counts, counts_cache


@require_GET
def github_counts(request):
    """Return only fixed public-repository counts, ignoring client query selectors."""
    backend = counts_cache()
    payload = cached_counts(backend) if backend is not None else bootstrap_counts()
    response = JsonResponse(payload)
    response["Cache-Control"] = "public, max-age=30"
    return response
