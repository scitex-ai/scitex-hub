"""
Project Instance Methods Mixin
Contains: All instance methods for Project model
"""

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)


class ProjectMethodsMixin:
    """Mixin containing all instance methods for Project model"""

    # ----------------------------------------
    # Class Methods for Name/Slug Generation
    # ----------------------------------------

    @classmethod
    def generate_unique_slug(cls, name, owner=None):
        """
        Generate a unique slug from project name (unique per owner, not globally)

        Follows GitHub repository naming rules:
        - Only alphanumeric, hyphens, underscores, periods
        - Cannot start or end with special characters
        - Max 100 characters
        """
        from django.utils.text import slugify

        # Use Django's slugify (handles unicode, converts to ASCII)
        base_slug = slugify(name)

        # Further sanitize for GitHub compatibility
        # GitHub allows: alphanumeric, hyphens, underscores, periods
        base_slug = re.sub(r"[^a-z0-9._-]", "-", base_slug.lower())

        # Remove leading/trailing special chars
        base_slug = re.sub(r"^[._-]+|[._-]+$", "", base_slug)

        # Ensure not empty
        if not base_slug:
            base_slug = "project"

        # Limit to 100 chars (GitHub limit)
        base_slug = base_slug[:100]

        # Check if slug is unique for this owner (if owner provided)
        if owner:
            if not cls.objects.filter(slug=base_slug, owner=owner).exists():
                return base_slug

            # If base slug exists for this owner, try with numbers
            counter = 1
            while True:
                unique_slug = f"{base_slug}-{counter}"
                if not cls.objects.filter(slug=unique_slug, owner=owner).exists():
                    return unique_slug
                counter += 1
        else:
            # Legacy behavior: check globally (for backward compatibility)
            if not cls.objects.filter(slug=base_slug).exists():
                return base_slug

            # If base slug exists globally, try with numbers
            counter = 1
            while True:
                unique_slug = f"{base_slug}-{counter}"
                if not cls.objects.filter(slug=unique_slug).exists():
                    return unique_slug
                counter += 1

    @classmethod
    def generate_unique_name(cls, base_name, owner):
        """Generate a unique project name for the given owner"""
        # First try the base name
        if not cls.objects.filter(name=base_name, owner=owner).exists():
            return base_name

        # If base name exists, try with numbers
        counter = 1
        while True:
            suffix = f"_{counter}"
            unique_name = f"{base_name[: 100 - len(suffix)]}{suffix}"
            if not cls.objects.filter(name=unique_name, owner=owner).exists():
                return unique_name
            counter += 1

    # ----------------------------------------
    # Validation Methods
    # ----------------------------------------

    @classmethod
    def validate_name_uniqueness(cls, name, owner, exclude_id=None):
        """Validate that project name is unique for the user"""
        queryset = cls.objects.filter(name=name, owner=owner)
        if exclude_id:
            queryset = queryset.exclude(id=exclude_id)
        return not queryset.exists()

    @classmethod
    def validate_repository_name(cls, name):
        """Validate a project name against GitHub's repository-name rules.

        Returns ``(is_valid, error_message)``. The single rule lives in
        ``scitex_hub.project`` (also ``scitex.project``), shared with the CLI
        and the Python API.
        """
        from scitex_hub.project import validate_project_name

        return validate_project_name(name)

    # ----------------------------------------
    # Name Conversion Methods
    # ----------------------------------------

    def get_github_safe_name(self):
        """Get a GitHub-safe repository name"""
        # GitHub repo names: alphanumeric, hyphens, underscores, periods
        # Cannot start/end with special chars, max 100 chars
        safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", self.name.lower())
        safe_name = re.sub(r"^[._-]+|[._-]+$", "", safe_name)
        safe_name = safe_name[:100]  # GitHub limit
        return safe_name or "scitex_project"

    def get_filesystem_safe_name(self):
        """Get a filesystem-safe directory name"""
        # Remove/replace characters that are problematic for filesystems
        safe_name = re.sub(r'[<>:"/\\|?*]', "_", self.name)
        safe_name = re.sub(r"\s+", "_", safe_name)  # Replace spaces with underscores
        safe_name = safe_name[:255]  # Filesystem limit
        return safe_name or "scitex_project"

    @staticmethod
    def extract_repo_name_from_url(git_url: str) -> str:
        """
        Extract repository name from Git URL, preserving the original name.

        Examples:
            https://github.com/user/my-repo.git -> my-repo
            https://github.com/user/MyRepo -> MyRepo
            git@github.com:user/awesome_project.git -> awesome_project

        Args:
            git_url: Git repository URL

        Returns:
            Repository name extracted from URL (preserves original case and valid characters)
        """
        git_url = git_url.strip()

        # Remove .git suffix if present
        if git_url.endswith(".git"):
            git_url = git_url[:-4]

        # Extract repo name (last part of path)
        # Works for both HTTPS and SSH formats
        repo_name = git_url.rstrip("/").split("/")[-1]

        # Only decode URL encoding if present, but keep original name otherwise
        try:
            from urllib.parse import unquote

            repo_name = unquote(repo_name)
        except (ValueError, TypeError, AttributeError):
            pass

        return repo_name or "imported-repo"

    # ----------------------------------------
    # URL and Access Methods
    # ----------------------------------------

    def get_absolute_url(self):
        """Get project detail URL using GitHub-style owner/project pattern"""
        from django.urls import reverse
        from django.urls.exceptions import NoReverseMatch

        owner_slug = self.effective_owner_slug
        try:
            return reverse(
                "project_app:detail",
                kwargs={"username": owner_slug, "slug": self.slug},
            )
        except NoReverseMatch:
            return f"/{owner_slug}/{self.slug}/"

    def is_public(self):
        """Check if repository is public"""
        return self.visibility == "public"

    def is_private(self):
        """Check if repository is private"""
        return self.visibility == "private"

    def has_member(self, user) -> bool:
        """Whether ``user`` is a member now (a membership that ended is none).

        Ask this, not ``collaborators``: that relation also holds ended ones.
        """
        if not getattr(user, "pk", None):
            return False
        from .project import active_membership_q

        return self.memberships.filter(active_membership_q(), user=user).exists()

    def can_view(self, user):
        """Check if user can view this repository"""
        # Public repositories are viewable by anyone
        if self.is_public():
            return True

        # Private repositories require authentication
        if not user or not user.is_authenticated:
            return False

        # Owner can always view
        if user == self.owner:
            return True

        # Check if user is a collaborator whose access has not expired
        from .project import active_membership_q

        return self.memberships.filter(active_membership_q(), user=user).exists()

    def _level_of(self, user) -> str:
        """The permission level of the user's live membership, or ``""``."""
        from .project import active_membership_q

        return (
            self.memberships.filter(active_membership_q(), user=user)
            .values_list("permission_level", flat=True)
            .first()
            or ""
        )

    def can_comment(self, user):
        """Whether ``user`` may write opinions here: issues, comments, reviews.

        The owner and members from ``comment`` on. A public project takes them
        from everybody who is signed in, as it always did.
        """
        if not user or not user.is_authenticated:
            return False
        if self.is_public() or user == self.owner:
            return True
        return self._level_of(user) in ("comment", "write", "admin")

    def can_manage(self, user) -> bool:
        """Whether ``user`` may invite, change roles, publish and delete here.

        The owner, or a member with the level ``admin`` who is not a guest. What
        belongs to the owner's account (money, keys, compute, links to other
        services) and handing the project over ask for the owner instead.
        """
        if not user or not user.is_authenticated:
            return False
        if user == self.owner:
            return True
        from apps.infra.project_app.services.guest_access import is_guest

        return self.memberships.filter(
            user=user, permission_level="admin", expires_at__isnull=True
        ).exists() and not is_guest(user)

    def can_edit(self, user):
        """Check if user can edit this repository"""
        if not user or not user.is_authenticated:
            return False

        # Owner can always edit
        if user == self.owner:
            return True

        # Check collaborator permissions (expired access grants nothing)
        return self._level_of(user) in ("write", "admin")

    # ----------------------------------------
    # Language Detection
    # ----------------------------------------

    def detect_and_save_language(self):
        """
        Auto-detect the primary programming language from project files
        and save it to the database.
        """
        from ..services.language_detector import detect_language_from_files

        if not self.data_location:
            return None

        try:
            project_path = Path(self.data_location)
            if not project_path.exists():
                return None

            detected_language = detect_language_from_files(project_path)
            if detected_language:
                self.primary_language = detected_language
                self.save(update_fields=["primary_language"])
                return detected_language

            return None
        except Exception as e:
            logger.warning(f"Failed to detect language for project {self.slug}: {e}")
            return None

    # ----------------------------------------
    # Storage Management
    # ----------------------------------------

    def update_storage_usage(self):
        """
        Calculate and update storage usage for this project

        Returns:
            int: Updated storage size in bytes
        """
        from apps.infra.project_app.services.project_filesystem import (
            get_project_filesystem_manager,
        )

        if not self.directory_created:
            return 0

        try:
            manager = get_project_filesystem_manager(self.owner)
            project_path = manager.get_project_root_path(self)

            if not project_path or not project_path.exists():
                return 0

            # Calculate total size of all files in project directory
            total_size = 0
            for item in project_path.rglob("*"):
                if item.is_file():
                    try:
                        total_size += item.stat().st_size
                    except (OSError, PermissionError):
                        # Skip files we can't access
                        pass

            # Update without triggering signals to avoid recursion
            from .project import Project

            Project.objects.filter(id=self.id).update(storage_used=total_size)
            self.storage_used = total_size

            return total_size

        except Exception as e:
            logger.error(f"Error updating storage for project {self.name}: {e}")
            return self.storage_used

    # ----------------------------------------
    # Property Helpers
    # ----------------------------------------

    @property
    def topics_list(self):
        """Split comma-separated topics into a list for template iteration."""
        if not self.topics:
            return []
        return [t.strip() for t in self.topics.split(",") if t.strip()]
