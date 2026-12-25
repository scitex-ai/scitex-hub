"""
Git Service for Writer Operations
Provides visual Git interface for non-technical users:
- Auto-commit on save
- Commit history visualization
- Diff display
- Branch management

Every call goes through ``project_git``: with the settings of the Hub, and only in
the writer folder's own repository.
"""

import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from apps.infra.project_app.services import project_git
from apps.infra.project_app.services.git_ref_validation import (
    END_OF_OPTIONS,
    is_valid_git_ref,
)
from apps.infra.project_app.services.keys_in_changes import check_commit
from apps.infra.project_app.services.project_git import bring

logger = logging.getLogger(__name__)

_SECONDS = 60
_START, _PART = "\x1e", "\x1f"
_HISTORY = _PART.join(["%H", "%an", "%ae", "%ct", "%P", "%B"]) + _PART
_CHANGES = {"A": "added", "D": "deleted", "R": "renamed", "C": "added"}
_NO_DIFF = {"files": [], "stats": {"files": 0, "insertions": 0, "deletions": 0}}

GITIGNORE = """# Compiled PDFs (temporary)
.preview/
*.aux
*.log
*.out
*.toc
*.synctex.gz
*.fls
*.fdb_latexmk

# System files
.DS_Store
Thumbs.db
*.swp
*.swo
*~

# IDE
.vscode/
.idea/
*.code-workspace
"""


class GitFailed(Exception):
    """What git wrote when a command failed; for the log."""


class GitService:
    """Git operations for writer manuscripts with user-friendly interface."""

    def __init__(
        self,
        writer_dir: Path,
        user_name: str = "SciTeX Writer",
        user_email: str = "writer@scitex.app",
    ):
        """
        Initialize Git service for a writer directory.

        Args:
            writer_dir: Path to writer directory (scitex/writer/)
            user_name: Git author name
            user_email: Git author email
        """
        self.writer_dir = Path(writer_dir)
        self.user_name = user_name
        self.user_email = user_email
        if not (self.writer_dir / ".git").exists():
            self._init_repo()

    def _git(self, *args: str, who: Optional[dict] = None) -> str:
        done = project_git.run(
            ["git", *args],
            cwd=self.writer_dir,
            env=who,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=_SECONDS,
        )
        if done.returncode:
            raise GitFailed(done.stderr.strip())
        return done.stdout

    def _init_repo(self) -> None:
        """A new repository with a first commit."""
        self.writer_dir.mkdir(parents=True, exist_ok=True)
        bring.create(self.writer_dir)
        logger.info(f"[Git] Initialized new repository at {self.writer_dir}")
        self._git("config", "user.name", self.user_name)
        self._git("config", "user.email", self.user_email)
        (self.writer_dir / ".gitignore").write_text(GITIGNORE)
        self.commit("Initial commit", auto_stage=True)

    def commit(
        self,
        message: str,
        author_name: Optional[str] = None,
        author_email: Optional[str] = None,
        auto_stage: bool = True,
    ) -> Optional[str]:
        """
        Create a commit with user-friendly message.

        Args:
            message: Commit message
            author_name: Override author name
            author_email: Override author email
            auto_stage: Automatically stage all changes

        Returns:
            Commit SHA if successful, None otherwise
        """
        name = author_name or self.user_name
        email = author_email or self.user_email
        who = {
            "GIT_AUTHOR_NAME": name,
            "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name,
            "GIT_COMMITTER_EMAIL": email,
        }
        try:
            if auto_stage:
                self._git("add", "-A")
            if not self._git("status", "--porcelain").strip():
                logger.info("[Git] No changes to commit")
                return None
            check_commit(self.writer_dir)
            self._git("commit", "--quiet", "--allow-empty", "-m", message, who=who)
            sha = self._git("rev-parse", "HEAD").strip()
            logger.info(f"[Git] Created commit {sha[:8]}: {message}")
            return sha
        except GitFailed as e:
            logger.error(f"[Git] Failed to commit: {e}")
            return None

    def get_commit_history(
        self, max_count: int = 50, branch: str = "HEAD"
    ) -> List[Dict]:
        """
        Get commit history for visualization.

        Args:
            max_count: Maximum number of commits to retrieve
            branch: Branch name (default: current branch)

        Returns:
            List of commit dictionaries with user-friendly info
        """
        try:
            told = self._git(
                "log",
                f"--max-count={int(max_count)}",
                f"--format={_START}{_HISTORY}",
                "--numstat",
                "--root",
                "--diff-merges=first-parent",
                END_OF_OPTIONS,
                branch,
                "--",
            )
        except GitFailed as e:
            logger.error(f"[Git] Failed to get history: {e}")
            return []
        commits = []
        for entry in told.split(_START)[1:]:
            sha, name, email, at, parents, message, numbers = entry.split(_PART, 6)
            stats = _numbers(numbers)
            commits.append(
                {
                    "sha": sha,
                    "sha_short": sha[:8],
                    "message": message.strip(),
                    "author_name": name,
                    "author_email": email,
                    "date": datetime.fromtimestamp(int(at)),
                    "date_relative": self._get_relative_time(int(at)),
                    "parent_shas": parents.split(),
                    "stats": {
                        "files_changed": len(stats),
                        "insertions": sum(added for added, _ in stats.values()),
                        "deletions": sum(gone for _, gone in stats.values()),
                    },
                }
            )
        return commits

    def _named(self, commit: str) -> str:
        """The full name of a commit; raises for anything else."""
        return self._git(
            "rev-parse", "--verify", "--quiet", END_OF_OPTIONS, f"{commit}^{{commit}}"
        ).strip()

    def get_diff(
        self, commit_sha: Optional[str] = None, compare_to: Optional[str] = None
    ) -> Dict:
        """
        Get diff for visualization.

        Args:
            commit_sha: Commit to show diff for (default: working directory)
            compare_to: Commit to compare against (default: previous commit)

        Returns:
            Dictionary with diff information
        """
        try:
            if commit_sha:
                new = self._named(commit_sha)
                if compare_to:
                    old = self._named(compare_to)
                else:
                    parents = self._git("rev-list", "--parents", "-n1", new).split()
                    # The empty tree stands before the first commit.
                    old = (
                        parents[1]
                        if len(parents) > 1
                        else self._git("hash-object", "-t", "tree", "/dev/null").strip()
                    )
                between = [old, new]
            else:
                old, new = self._named("HEAD"), None
                between = [old]
            changes = self._git("diff", "--name-status", "-M", "-z", *between, "--")
            files = [
                self._file_diff(kind, before, after, old, new, between)
                for kind, before, after in _changed(changes)
            ]
        except GitFailed as e:
            logger.error(f"[Git] Failed to get diff: {e}")
            return _NO_DIFF
        return {
            "files": files,
            "stats": {
                "files": len(files),
                "insertions": sum(f["insertions"] for f in files),
                "deletions": sum(f["deletions"] for f in files),
            },
        }

    def _file_diff(self, kind, before, after, old, new, between) -> Dict:
        paths = list(dict.fromkeys([before, after]))
        text = self._git("--literal-pathspecs", "diff", "-M", *between, "--", *paths)
        body = text.partition("\n@@")[2].splitlines()
        if new:
            modified = "" if kind == "D" else self._content(new, after)
        else:  # the working directory
            modified = self._working_file(after)
        return {
            "path": after,
            "change_type": _CHANGES.get(kind, "modified"),
            "diff": text,
            "insertions": sum(line.startswith("+") for line in body),
            "deletions": sum(line.startswith("-") for line in body),
            "original_content": "" if kind == "A" else self._content(old, before),
            "modified_content": modified,
        }

    def _content(self, commit: str, path: str) -> str:
        try:
            return self._git("cat-file", "blob", f"{commit}:{path}")
        except GitFailed as e:
            logger.debug(f"[Git] Could not read {path}: {e}")
            return ""

    def _working_file(self, path: str) -> str:
        file = self.writer_dir / path
        if file.is_symlink() or not file.is_file():
            return ""
        return file.read_text(encoding="utf-8", errors="replace")

    def get_branches(self) -> List[Dict]:
        """
        Get list of branches for visualization.

        Returns:
            List of branch dictionaries
        """
        fields = ["%(refname:short)", "%(HEAD)", "%(objectname)"]
        fields += ["%(committerdate:unix)", "%(contents)"]
        try:
            told = self._git(
                "for-each-ref",
                f"--format={_START}{_PART.join(fields)}",
                "refs/heads",
            )
        except GitFailed as e:
            logger.error(f"[Git] Failed to get branches: {e}")
            return []
        branches = []
        for entry in told.split(_START)[1:]:
            name, current, sha, at, message = entry.split(_PART, 4)
            branches.append(
                {
                    "name": name,
                    "is_current": current == "*",
                    "commit_sha": sha,
                    "commit_sha_short": sha[:8],
                    "commit_message": message.strip(),
                    "last_commit_date": datetime.fromtimestamp(int(at)),
                }
            )
        return branches

    def create_branch(
        self, branch_name: str, from_commit: Optional[str] = None
    ) -> bool:
        """
        Create a new branch.

        Args:
            branch_name: Name of new branch
            from_commit: Commit to branch from (default: current HEAD)

        Returns:
            True if successful
        """
        if not is_valid_git_ref(branch_name):
            return False
        try:
            self._git("branch", branch_name, self._named(from_commit or "HEAD"))
            logger.info(f"[Git] Created branch '{branch_name}'")
            return True
        except GitFailed as e:
            logger.error(f"[Git] Failed to create branch: {e}")
            return False

    def switch_branch(self, branch_name: str) -> bool:
        """
        Switch to a different branch.

        Args:
            branch_name: Name of branch to switch to

        Returns:
            True if successful
        """
        if not is_valid_git_ref(branch_name):
            return False
        try:
            if self._git("status", "--porcelain", "--untracked-files=no").strip():
                logger.warning("[Git] Working directory has uncommitted changes")
                return False
            self._git("checkout", "--quiet", branch_name, "--")
            logger.info(f"[Git] Switched to branch '{branch_name}'")
            return True
        except GitFailed as e:
            logger.error(f"[Git] Failed to switch branch: {e}")
            return False

    def get_status(self) -> Dict:
        """
        Get current repository status.

        Returns:
            Dictionary with status information
        """
        try:
            branch = self._git("branch", "--show-current").strip()
            told = self._git("status", "--porcelain", "-z", "--untracked-files=all")
        except GitFailed as e:
            logger.error(f"[Git] Failed to get status: {e}")
            return {"clean": True, "files": []}
        modified, staged, untracked = [], [], []
        items = iter(told.split("\0"))
        for item in items:
            if not item:
                continue
            code, path = item[:2], item[3:]
            if "R" in code or "C" in code:
                next(items, None)  # the former name
            if code == "??":
                untracked.append(path)
                continue
            if code[0] != " ":
                staged.append(path)
            if code[1] != " ":
                modified.append(path)
        return {
            "branch": branch,
            "clean": not (modified or staged),
            "files": {"modified": modified, "staged": staged, "untracked": untracked},
        }

    def _get_relative_time(self, timestamp: int) -> str:
        """Convert timestamp to relative time string."""
        now = datetime.now()
        commit_time = datetime.fromtimestamp(timestamp)
        delta = now - commit_time

        if delta.days > 365:
            years = delta.days // 365
            return f"{years} year{'s' if years > 1 else ''} ago"
        elif delta.days > 30:
            months = delta.days // 30
            return f"{months} month{'s' if months > 1 else ''} ago"
        elif delta.days > 0:
            return f"{delta.days} day{'s' if delta.days > 1 else ''} ago"
        elif delta.seconds > 3600:
            hours = delta.seconds // 3600
            return f"{hours} hour{'s' if hours > 1 else ''} ago"
        elif delta.seconds > 60:
            minutes = delta.seconds // 60
            return f"{minutes} minute{'s' if minutes > 1 else ''} ago"
        else:
            return "just now"


def _numbers(text: str) -> dict[str, tuple[int, int]]:
    """``path -> (added, removed)`` of ``--numstat``; a binary file counts as 0."""
    out = {}
    for line in text.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3:
            added, gone, path = parts
            out[path] = (
                int(added) if added.isdigit() else 0,
                int(gone) if gone.isdigit() else 0,
            )
    return out


def _changed(text: str):
    """``(kind, former path, path)`` of ``--name-status -z``."""
    items = iter(text.split("\0"))
    for kind in items:
        if not kind:
            continue
        before = next(items)
        after = next(items) if kind[0] in "RC" else before
        yield kind[0], before, after


# EOF
