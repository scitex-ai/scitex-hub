from django.contrib.auth.models import User
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.infra.auth_app.internal_accounts import exclude_internal
from apps.infra.project_app.models import Project
from apps.infra.project_app.models.repository.project import member_of_q
from apps.workspace.scholar_app.middleware.rate_limit import rate_limit

from .header_search import grouped_search_results
from .models import GlobalSearchQuery


def unified_search(request):
    """
    Unified search across users, repositories, and more.

    Query params:
    - q: search query
    - type: all|users|repositories|code|papers
    """
    query = request.GET.get("q", "").strip()
    search_type = request.GET.get("type", "all")

    # AJAX request returns content-only partial
    is_ajax = request.headers.get("X-Workspace-Shell") == "1"

    if not query:
        template = (
            "search_app/search_results_partial.html"
            if is_ajax
            else "search_app/search_results.html"
        )
        return render(
            request,
            template,
            {
                "query": "",
                "search_type": search_type,
                "users": [],
                "repositories": [],
                "total_results": 0,
            },
        )

    # Log search query
    search_log = GlobalSearchQuery.objects.create(
        query=query,
        search_type=search_type,
        user=request.user if request.user.is_authenticated else None,
    )

    results = {}
    total_results = 0

    # Search users
    if search_type in ["all", "users"]:
        users = search_users(query, request.user)
        results["users"] = users
        total_results += len(users)

    # Search repositories
    if search_type in ["all", "repositories"]:
        repositories = search_repositories(query, request.user)
        results["repositories"] = repositories
        total_results += len(repositories)

    # Update results count
    search_log.results_count = total_results
    search_log.save()

    context = {
        "query": query,
        "search_type": search_type,
        "users": results.get("users", []),
        "repositories": results.get("repositories", []),
        "total_results": total_results,
    }

    template = (
        "search_app/search_results_partial.html"
        if is_ajax
        else "search_app/search_results.html"
    )
    return render(request, template, context)


def listed_users():
    """Users a search may name: active people whose own profile is public."""
    return exclude_internal(User.objects.filter(is_active=True)).filter(
        profile__is_public=True, profile__profile_visibility="public"
    )


def search_users(query, current_user=None, limit=20):
    """Users whose username, name, institution, interests or bio contain ``query``."""
    # ``profile`` (accounts_app.UserProfile) is what the profile page edits;
    # ``auth_profile`` has neither an avatar nor research interests.
    users = (
        listed_users()
        .filter(
            Q(username__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
            | Q(profile__institution__icontains=query)
            | Q(profile__research_interests__icontains=query)
            | Q(profile__bio__icontains=query)
        )
        .select_related("profile")
        .order_by("username")[:limit]
    )

    # Format results
    results = []
    for user in users:
        profile = user.profile
        results.append(
            {
                "username": user.username,
                "full_name": user.get_full_name() or user.username,
                "avatar_url": profile.avatar.url if profile.avatar else None,
                "institution": profile.institution,
                "bio": profile.bio[:100],
                "url": f"/{user.username}/",
            }
        )

    return results


def search_repositories(query, current_user=None, limit=20):
    """
    Search for repositories by name or description.
    Respects privacy: only shows public repos or repos user has access to.
    """
    # Base queryset with optimizations
    repos = Project.objects.select_related("owner", "org_owner")

    # Apply visibility filter
    if current_user and current_user.is_authenticated:
        # Show: public repos + user's own repos + repos they collaborate on
        repos = repos.filter(
            Q(visibility="public") | Q(owner=current_user) | member_of_q(current_user)
        ).distinct()
    else:
        # Visitor: only public repos
        repos = repos.filter(visibility="public")

    # Apply search filter
    repos = repos.filter(Q(name__icontains=query) | Q(description__icontains=query))[
        :limit
    ]

    # Format results
    results = []
    for repo in repos:
        # Get star count
        from apps.infra.social_app.models import RepositoryStar

        star_count = RepositoryStar.get_star_count(repo)

        results.append(
            {
                "name": repo.name,
                "slug": repo.slug,
                "owner_username": repo.effective_owner_slug,
                "description": repo.description[:150] if repo.description else "",
                "visibility": repo.visibility,
                "star_count": star_count,
                "updated_at": repo.updated_at,
                "url": repo.get_absolute_url(),
            }
        )

    return results


def autocomplete(request):
    """
    Autocomplete API for search suggestions.
    Returns users and repositories matching the query.
    """
    query = request.GET.get("q", "").strip()

    if len(query) < 2:
        return JsonResponse({"suggestions": []})

    suggestions = []

    # Search users (top 5)
    users = listed_users().filter(
        Q(username__istartswith=query)
        | Q(first_name__istartswith=query)
        | Q(last_name__istartswith=query)
    )[:5]

    for user in users:
        suggestions.append(
            {
                "type": "user",
                "icon": "👤",
                "title": user.get_full_name() or user.username,
                "subtitle": f"@{user.username}",
                "url": f"/{user.username}/",
            }
        )

    # Search repositories (top 5)
    repos = Project.objects.select_related("owner", "org_owner").filter(
        Q(name__icontains=query) | Q(description__icontains=query)
    )

    # Filter by visibility
    if request.user.is_authenticated:
        repos = repos.filter(
            Q(visibility="public") | Q(owner=request.user) | member_of_q(request.user)
        ).distinct()
    else:
        repos = repos.filter(visibility="public")

    repos = repos[:5]

    for repo in repos:
        visibility_icon = "🔒" if repo.visibility == "private" else "📘"
        suggestions.append(
            {
                "type": "repository",
                "icon": visibility_icon,
                "title": repo.name,
                "subtitle": f"{repo.effective_owner_slug}/{repo.slug}",
                "url": repo.get_absolute_url(),
            }
        )

    # Search chat conversations (top 5, authenticated only)
    if request.user.is_authenticated:
        try:
            from apps.infra.llm_app.models import ChatSession

            chats = (
                ChatSession.objects.filter(
                    user=request.user,
                    is_archived=False,
                )
                .filter(Q(title__icontains=query) | Q(messages__text__icontains=query))
                .distinct()
                .order_by("-updated_at")[:5]
            )

            for chat in chats:
                suggestions.append(
                    {
                        "type": "conversation",
                        "icon": "💬",
                        "title": chat.title or "Untitled chat",
                        "subtitle": f"Chat · {chat.updated_at.strftime('%b %d')}",
                        "url": f"/chat/{chat.share_token}/",
                    }
                )
        except Exception:
            pass

    # Search files in user's active project (top 5)
    if request.user.is_authenticated:
        try:
            from apps.infra.project_app.utils.gitea_api import search_files_in_repo

            profile = getattr(request.user, "profile", None)
            active_project = profile.get_active_project() if profile else None
            if active_project:
                files = search_files_in_repo(
                    active_project.owner.username,
                    active_project.slug,
                    query,
                    limit=5,
                )
                for f in files:
                    suggestions.append(
                        {
                            "type": "file",
                            "icon": "📄",
                            "title": f.get("name", f.get("path", "")),
                            "subtitle": f"{active_project.slug}/{f.get('path', '')}",
                            "url": f"/{active_project.owner.username}/{active_project.slug}/src/branch/main/{f.get('path', '')}",
                        }
                    )
        except Exception:
            pass

    return JsonResponse({"suggestions": suggestions})


@require_GET
@rate_limit("api_header_search")
def header_search_api(request):
    """Grouped command-palette results, access-checked for request.user."""
    query = request.GET.get("q", "")
    return JsonResponse(
        {"query": query, "groups": grouped_search_results(request, query)}
    )


def search_stats(request):
    """Get search statistics and trending queries"""
    popular_queries = GlobalSearchQuery.get_popular_queries(limit=10)

    return JsonResponse(
        {
            "popular_queries": list(popular_queries),
            "total_searches": GlobalSearchQuery.objects.count(),
        }
    )
