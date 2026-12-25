from django.shortcuts import get_object_or_404, render
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from django.contrib.auth.models import User
from django.db.models import Count
from django.utils.translation import gettext
from apps.infra.project_app.models import Project
from apps.infra.project_app.models.repository.project_managers import (
    public_project_count,
)
from .models import UserFollow, RepositoryStar, Activity


@login_required
@require_http_methods(["POST"])
def follow_user(request, username):
    """Follow a user"""
    target_user = get_object_or_404(User, username=username)

    # Can't follow yourself
    if request.user == target_user:
        return JsonResponse(
            {"success": False, "error": gettext("You cannot follow yourself.")},
            status=400,
        )

    # Check if already following
    if UserFollow.is_following(request.user, target_user):
        return JsonResponse(
            {"success": False, "error": gettext("You follow this person already.")},
            status=400,
        )

    # Create follow relationship
    UserFollow.objects.create(follower=request.user, following=target_user)

    # Create activity
    Activity.create_follow_activity(request.user, target_user)

    return JsonResponse(
        {
            "success": True,
            "message": f"Now following {target_user.username}",
            "followers_count": UserFollow.get_followers_count(target_user),
            "following_count": UserFollow.get_following_count(request.user),
        }
    )


@login_required
@require_http_methods(["POST"])
def unfollow_user(request, username):
    """Unfollow a user"""
    target_user = get_object_or_404(User, username=username)

    # Delete follow relationship
    deleted_count, _ = UserFollow.objects.filter(
        follower=request.user, following=target_user
    ).delete()

    if deleted_count == 0:
        return JsonResponse(
            {"success": False, "error": gettext("You do not follow this person.")},
            status=400,
        )

    return JsonResponse(
        {
            "success": True,
            "message": f"Unfollowed {target_user.username}",
            "followers_count": UserFollow.get_followers_count(target_user),
            "following_count": UserFollow.get_following_count(request.user),
        }
    )


def _project_or_404(request, username, slug):
    """The project, if this viewer can open it. Otherwise the same 404 as for a
    project that is not there."""
    return get_object_or_404(
        Project.objects.for_user(request.user), slug=slug, owner__username=username
    )


@login_required
@require_http_methods(["POST"])
def star_repository(request, username, slug):
    """Star a repository"""
    project = _project_or_404(request, username, slug)

    # Check if already starred
    if RepositoryStar.is_starred(request.user, project):
        return JsonResponse(
            {"success": False, "error": gettext("You have starred this already.")},
            status=400,
        )

    # Create star
    RepositoryStar.objects.create(user=request.user, project=project)

    # Create activity
    Activity.create_star_activity(request.user, project)

    return JsonResponse(
        {
            "success": True,
            "message": f"Starred {project.name}",
            "star_count": RepositoryStar.get_star_count(project),
        }
    )


@login_required
@require_http_methods(["POST"])
def unstar_repository(request, username, slug):
    """Unstar a repository"""
    project = _project_or_404(request, username, slug)

    # Delete star
    deleted_count, _ = RepositoryStar.objects.filter(
        user=request.user, project=project
    ).delete()

    if deleted_count == 0:
        return JsonResponse(
            {"success": False, "error": gettext("You have not starred this.")},
            status=400,
        )

    return JsonResponse(
        {
            "success": True,
            "message": f"Unstarred {project.name}",
            "star_count": RepositoryStar.get_star_count(project),
        }
    )


@require_http_methods(["GET"])
def followers_list(request, username):
    """List followers of a user"""
    user = get_object_or_404(User, username=username)
    followers = UserFollow.objects.filter(following=user).select_related(
        "follower__profile"
    )

    followers_data = [
        {
            "username": f.follower.username,
            "full_name": f.follower.get_full_name(),
            "avatar_url": (
                f.follower.profile.avatar.url
                if hasattr(f.follower, "profile") and f.follower.profile.avatar
                else None
            ),
            "followed_at": f.created_at.isoformat(),
        }
        for f in followers
    ]

    return JsonResponse(
        {"success": True, "count": len(followers_data), "followers": followers_data}
    )


@require_http_methods(["GET"])
def following_list(request, username):
    """List users that this user is following"""
    user = get_object_or_404(User, username=username)
    following = UserFollow.objects.filter(follower=user).select_related("following")

    following_data = [
        {
            "username": f.following.username,
            "full_name": f.following.get_full_name(),
            "avatar_url": (
                f.following.profile.avatar.url
                if hasattr(f.following, "profile") and f.following.profile.avatar
                else None
            ),
            "followed_at": f.created_at.isoformat(),
        }
        for f in following
    ]

    return JsonResponse(
        {"success": True, "count": len(following_data), "following": following_data}
    )


@require_http_methods(["GET"])
def stargazers_list(request, username, slug):
    """List users who starred a repository"""
    project = _project_or_404(request, username, slug)

    stars = RepositoryStar.objects.filter(project=project).select_related(
        "user__profile"
    )

    stargazers_data = [
        {
            "username": s.user.username,
            "full_name": s.user.get_full_name(),
            "avatar_url": (
                s.user.profile.avatar.url
                if hasattr(s.user, "profile") and s.user.profile.avatar
                else None
            ),
            "starred_at": s.starred_at.isoformat(),
        }
        for s in stars
    ]

    return JsonResponse(
        {"success": True, "count": len(stargazers_data), "stargazers": stargazers_data}
    )


def explore(request):
    """
    Explore page showing public repositories and trending content.
    GitHub-style explore/discover page.
    """
    tab = request.GET.get("tab", "repositories")

    context = {
        "tab": tab,
    }

    if tab == "repositories":
        # Get public repositories, ordered by stars and recent activity
        repositories = (
            Project.objects.filter(visibility="public")
            .annotate(star_count=Count("stars"))
            .select_related("owner")
            .order_by("-star_count", "-updated_at")[:20]
        )

        context["repositories"] = repositories

    elif tab == "users":
        # Get active users with public profiles, excluding visitor accounts
        users = (
            User.objects.filter(is_active=True)
            .exclude(username__startswith="visitor-")
            .annotate(
                repo_count=public_project_count(),
                follower_count=Count("followers", distinct=True),
            )
            .order_by("-follower_count", "-repo_count")[:20]
        )

        context["users"] = users

    return render(request, "social_app/explore.html", context)


@login_required
def notifications(request):
    """
    User notifications page.
    Shows activity notifications, follow notifications, star notifications, etc.
    """
    # For now, this is a placeholder
    # In the future, this will show actual notifications from a Notification model

    context = {
        "has_notifications": False,
        "notifications": [],
    }

    return render(request, "social_app/notifications.html", context)
