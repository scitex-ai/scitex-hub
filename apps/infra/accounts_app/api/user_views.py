"""
User API Views

RESTful API endpoints for user-related operations.
"""

from django.contrib.auth.models import User
from django.http import JsonResponse


def api_search_users(request):
    """
    API endpoint to search for users by username.
    Used for collaborator autocomplete.

    Query params:
        q: Search query (username)

    Returns:
        JSON response with matching users: names, never an address
    """
    if not getattr(request.user, "is_authenticated", False):
        from apps.infra.accounts_app.auth import authenticate_api_key

        if authenticate_api_key(request) is None:
            return JsonResponse({"error": "authentication required"}, status=401)

    query = request.GET.get("q", "").strip()

    if len(query) < 2:
        return JsonResponse({"users": []})

    # Search by username (case-insensitive, contains)
    users = User.objects.filter(is_active=True, username__icontains=query)[:10]

    users_data = [
        {
            "id": u.id,
            "username": u.username,
            "full_name": u.get_full_name() or u.username,
        }
        for u in users
    ]

    return JsonResponse({"users": users_data})
