"""
Git Operations Manager Module

Handles Git repository cloning and integration with SSH key management.
"""

import logging
import re
from typing import Optional, Tuple

from django.utils.translation import gettext as _

from ...git_source_safety import clone_tenant_source
from ...models import Project
from ..agent_environment import try_record_environment
from ..failed_answer import PROJECT_FOLDER_NOT_FOUND, did_not_work, told
from ..git_words import git_failed
from ..project_git import bring

logger = logging.getLogger(__name__)


def _clone_words(why: str, project) -> str:
    """The sentence for a repository that could not be brought in."""
    words = git_failed(why, project, what="clone")
    if why.startswith("Repository URL not accepted"):
        return _("This address cannot be used. Give the https address of a repository.")
    if "import size limit" in why:
        return _("The repository is too large to be brought in.")
    if re.search(r"repository .*not found|could not read username", why, re.I):
        return _(
            "The repository was not found, or it is private. Check the address, and "
            "for a private repository your SSH key."
        )
    if re.search(r"could not resolve host|unable to access", why, re.I):
        return _("The server of this repository cannot be reached now.")
    return words


class GitOperationsManager:
    """Manages Git-related filesystem operations."""

    def __init__(self, filesystem_manager):
        """
        Initialize GitOperationsManager.

        Args:
            filesystem_manager: Parent ProjectFilesystemManager instance
        """
        self.manager = filesystem_manager

    def clone_from_git(
        self, project: Project, git_url: str, use_ssh: bool = True
    ) -> Tuple[bool, Optional[str]]:
        """
        Clone a Git repository into the project directory.

        Args:
            project: Project instance
            git_url: Git repository URL
            use_ssh: If True and SSH key exists, use SSH for cloning

        Returns:
            Tuple of (success: bool, error_message: Optional[str])
        """
        try:
            project_path = self.manager.get_project_root_path(project)
            if not project_path or not project_path.exists():
                return False, str(PROJECT_FOLDER_NOT_FOUND)

            env = {}
            ssh_used = False

            if use_ssh:
                ssh_env = self._get_ssh_environment()
                if ssh_env:
                    env = dict(ssh_env)
                    ssh_used = True

            with bring.beside(project_path) as folder:
                prepared = folder / "repo"
                ok, error_msg = clone_tenant_source(git_url, prepared, env=env)
                if not ok:
                    return False, _clone_words(error_msg, project)

                # The files made at the creation of the project go, and all of the
                # repository comes at once.
                bring.put_in_place(prepared, project_path)

            if ssh_used:
                self._mark_ssh_key_used()

            # The copy above replaced the folder, including any record made
            # before it; an imported project's own record is kept.
            try_record_environment(project_path)
            return True, None

        except FileNotFoundError:
            logger.exception("git was not found")
            return False, did_not_work()
        except Exception as e:
            logger.exception("Error cloning from git")
            return False, told(e)

    def _get_ssh_environment(self) -> Optional[dict]:
        """Get SSH environment if SSH key is available.

        Returns:
            Environment dict with SSH setup, or None if not available
        """
        try:
            from .ssh_manager import SSHKeyManager

            ssh_manager = SSHKeyManager(self.manager.user)

            if ssh_manager.has_ssh_key():
                return ssh_manager.get_ssh_env()

            return None
        except Exception as e:
            logger.debug(f"SSH key not available: {e}")
            return None

    def _mark_ssh_key_used(self):
        """Mark the SSH key as used."""
        try:
            from .ssh_manager import SSHKeyManager

            ssh_manager = SSHKeyManager(self.manager.user)
            ssh_manager.mark_key_used()
        except Exception as e:
            logger.debug(f"Could not mark SSH key as used: {e}")
