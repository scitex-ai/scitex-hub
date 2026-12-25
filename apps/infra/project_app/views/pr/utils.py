"""
Pull Request Utilities

Helper functions for PR operations.
"""

from django.utils import timezone
from itertools import chain
from operator import attrgetter
import logging

from apps.infra.project_app.models import PullRequestCommit
from apps.infra.project_app.services import project_git
from apps.infra.project_app.services.git_ref_validation import (
    END_OF_OPTIONS,
    is_valid_git_ref,
)
from apps.infra.project_app.services.hidden_files import git_paths_left_out

logger = logging.getLogger(__name__)


def get_project_branches(project):
    """
    Get list of branches for a project.

    Returns:
        list: Branch names
    """
    try:
        from apps.infra.project_app.services.project_filesystem import (
            get_project_filesystem_manager,
        )

        manager = get_project_filesystem_manager(project.owner)
        project_path = manager.get_project_root_path(project)

        if not project_path or not project_path.exists():
            return []

        # Get branches from git
        result = project_git.run(
            ["git", "branch", "-a"],
            cwd=project_path,
            capture_output=True,
            text=True,
            timeout=10,
        )

        if result.returncode != 0:
            return []

        # Parse branch names
        branches = []
        for line in result.stdout.split("\n"):
            line = line.strip()
            if line and not line.startswith("*"):
                # Remove remote prefix
                branch = line.replace("remotes/origin/", "")
                if branch not in branches:
                    branches.append(branch)

        return sorted(branches)

    except Exception as e:
        logger.error(f"Failed to get branches: {e}")
        return []


def compare_branches(project, base, head):
    """
    Compare two branches.

    Returns:
        dict: Comparison data (commits, files changed, diff)
    """
    try:
        from apps.infra.project_app.services.project_filesystem import (
            get_project_filesystem_manager,
        )

        manager = get_project_filesystem_manager(project.owner)
        project_path = manager.get_project_root_path(project)

        if not project_path or not project_path.exists():
            return None

        # ``base`` / ``head`` arrive from the request (pr_create GET/POST,
        # pr_compare URL). A value beginning with ``-`` would be parsed by git
        # as an option (e.g. ``--output=<abs-path>`` → arbitrary host-file
        # write), so reject anything that is not a plain revision before it
        # reaches the argv, and terminate options with ``--end-of-options``.
        if not (is_valid_git_ref(base) and is_valid_git_ref(head)):
            logger.warning("Rejected invalid branch ref in compare: %r...%r", base, head)
            return None

        # Get diff between branches
        result = project_git.run(
            ["git", "diff", "--stat", END_OF_OPTIONS, f"{base}...{head}"],
            cwd=project_path,
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            return None

        # Get commit count
        commit_result = project_git.run(
            ["git", "rev-list", "--count", END_OF_OPTIONS, f"{base}..{head}"],
            cwd=project_path,
            capture_output=True,
            text=True,
            timeout=10,
        )

        commit_count = (
            int(commit_result.stdout.strip()) if commit_result.returncode == 0 else 0
        )

        return {
            "base": base,
            "head": head,
            "commit_count": commit_count,
            "diff_stat": result.stdout,
        }

    except Exception as e:
        logger.error(f"Failed to compare branches: {e}")
        return None


def get_pr_diff(project, pr, user):
    """
    Get diff for a PR, without files that *user* must not be given.

    Returns:
        tuple: (diff_data: str, changed_files: list)
    """
    try:
        from apps.infra.project_app.services.project_filesystem import (
            get_project_filesystem_manager,
        )

        manager = get_project_filesystem_manager(project.owner)
        project_path = manager.get_project_root_path(project)

        if not project_path or not project_path.exists():
            return None, []

        left_out = git_paths_left_out(user, project)
        # Get full diff. Branch names are terminated with ``--end-of-options``
        # so a stored ``-``-leading ref can never be read by git as an option.
        result = project_git.run(
            [
                "git",
                "diff",
                END_OF_OPTIONS,
                f"{pr.target_branch}...{pr.source_branch}",
                "--",
                *left_out,
            ],
            cwd=project_path,
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            return None, []

        diff_data = result.stdout

        # Get changed files
        files_result = project_git.run(
            [
                "git",
                "diff",
                "--name-status",
                END_OF_OPTIONS,
                f"{pr.target_branch}...{pr.source_branch}",
                "--",
                *left_out,
            ],
            cwd=project_path,
            capture_output=True,
            text=True,
            timeout=10,
        )

        changed_files = []
        if files_result.returncode == 0:
            for line in files_result.stdout.split("\n"):
                if line.strip():
                    parts = line.split("\t")
                    if len(parts) >= 2:
                        changed_files.append(
                            {
                                "status": parts[0],
                                "path": parts[1],
                            }
                        )

        return diff_data, changed_files

    except Exception as e:
        logger.error(f"Failed to get PR diff: {e}")
        return None, []


def get_pr_checks(project, pr):
    """
    Get CI/CD checks status for a PR.

    Returns:
        list: Check results
    """
    # TODO: Implement integration with CI/CD system (GitHub Actions equivalent)
    # For now, return empty list
    return []


def get_pr_timeline(pr):
    """
    Get merged timeline of comments and events.

    Returns:
        list: Timeline items sorted chronologically
    """
    # Get comments and events
    comments = list(
        pr.comments.filter(parent_comment__isnull=True).select_related("author")
    )
    events = list(pr.events.select_related("actor"))

    # Merge and sort by created_at
    timeline = sorted(chain(comments, events), key=attrgetter("created_at"))

    return timeline


def sync_pr_commits(pr):
    """
    Sync commits from git to PR.

    Args:
        pr: PullRequest instance
    """
    try:
        from apps.infra.project_app.services.project_filesystem import (
            get_project_filesystem_manager,
        )

        manager = get_project_filesystem_manager(pr.project.owner)
        project_path = manager.get_project_root_path(pr.project)

        if not project_path or not project_path.exists():
            return

        # Get commits between base and head
        result = project_git.run(
            [
                "git",
                "log",
                "--format=%H|%an|%ae|%at|%s",
                END_OF_OPTIONS,
                f"{pr.target_branch}..{pr.source_branch}",
            ],
            cwd=project_path,
            capture_output=True,
            text=True,
            timeout=30,
        )

        if result.returncode != 0:
            return

        # Parse and create commit records
        for line in result.stdout.split("\n"):
            if not line.strip():
                continue

            parts = line.split("|")
            if len(parts) >= 5:
                commit_hash, author_name, author_email, timestamp, message = parts[:5]

                # Create or update commit
                PullRequestCommit.objects.get_or_create(
                    pull_request=pr,
                    commit_hash=commit_hash,
                    defaults={
                        "commit_message": message,
                        "author_name": author_name,
                        "author_email": author_email,
                        "committed_at": timezone.datetime.fromtimestamp(int(timestamp)),
                    },
                )

    except Exception as e:
        logger.error(f"Failed to sync PR commits: {e}")


def check_pr_conflicts(pr):
    """
    Check if PR has merge conflicts.

    Args:
        pr: PullRequest instance
    """
    try:
        from apps.infra.project_app.services.project_filesystem import (
            get_project_filesystem_manager,
        )

        manager = get_project_filesystem_manager(pr.project.owner)
        project_path = manager.get_project_root_path(pr.project)

        if not project_path or not project_path.exists():
            return

        # Try to merge (dry run). Both refs are user-set branch names, so
        # terminate options before them.
        result = project_git.run(
            ["git", "merge-tree", END_OF_OPTIONS, pr.target_branch, pr.source_branch],
            cwd=project_path,
            capture_output=True,
            text=True,
            timeout=30,
        )

        # Check for conflicts in output
        has_conflicts = "CONFLICT" in result.stdout

        # Update PR
        pr.has_conflicts = has_conflicts
        if has_conflicts:
            # Parse conflict files
            conflict_files = []
            for line in result.stdout.split("\n"):
                if "CONFLICT" in line:
                    # Extract filename from conflict message
                    parts = line.split()
                    if len(parts) > 2:
                        conflict_files.append(parts[-1])
            pr.conflict_files = conflict_files

        pr.save(update_fields=["has_conflicts", "conflict_files"])

    except Exception as e:
        logger.error(f"Failed to check PR conflicts: {e}")
