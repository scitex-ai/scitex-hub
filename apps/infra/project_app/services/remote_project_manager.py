#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Remote Project Manager

Manages remote filesystem projects with TRAMP-like on-demand access via SSHFS.

Key Features:
- SSHFS mounting on-demand (lazy loading)
- Auto-unmount after timeout (privacy)
- No local data storage
- No Git support (prevents confusion)

Re-exports from specialized submodules:
- remote_project_mount: Mount management methods
- remote_project_files: File operations (CRUD)
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Optional, Tuple

from django.utils import timezone

from apps.infra.project_app.ssh_host_key import ssh_failed
from apps.infra.project_app.ssh_safety import (
    HostNotReached,
    minimal_ssh_env,
    ssh_probe_argv,
)
from config.data_roots import remote_projects_root

from .failed_answer import ssh_did_not_work, told
from .remote_project_files import RemoteFilesMixin
from .remote_project_mount import RemoteMountMixin

logger = logging.getLogger(__name__)


class RemoteProjectManager(RemoteMountMixin, RemoteFilesMixin):
    """
    Manage remote filesystem projects with TRAMP-like on-demand access.

    Example usage:
        >>> from apps.infra.project_app.models import Project
        >>> project = Project.objects.get(slug='my-remote-project')
        >>> manager = RemoteProjectManager(project)
        >>>
        >>> # Ensure mounted (automatic on first access)
        >>> success, error = manager.ensure_mounted()
        >>>
        >>> # Read file
        >>> success, content, error = manager.read_file('README.md')
        >>>
        >>> # Write file
        >>> success, error = manager.write_file('test.txt', 'Hello World')
        >>>
        >>> # List directory
        >>> success, entries, error = manager.list_directory('.')
        >>>
        >>> # Unmount
        >>> success, error = manager.unmount()
    """

    def __init__(self, project):
        """
        Initialize remote project manager.

        Args:
            project: Project instance (must be project_type='remote')

        Raises:
            ValueError: If project is not type 'remote'
        """
        if project.project_type != "remote":
            raise ValueError(f"Project {project.slug} is not a remote project")

        if not hasattr(project, "remote_config") or not project.remote_config:
            raise ValueError(f"Project {project.slug} has no remote configuration")

        self.project = project
        self.config = project.remote_config

        # Mount point: /tmp/scitex_remote/{user_id}/{project_slug}/
        self.mount_base = remote_projects_root()
        self.mount_point = self.mount_base / str(project.owner.id) / project.slug

    def test_connection(self, runner=subprocess.run) -> Tuple[bool, Optional[str]]:
        """
        Test SSH connection to remote system.

        SECURITY: the argv is built by ssh_probe_argv, which VALIDATES
        ssh_username / ssh_host (RemoteProjectConfig copies them verbatim
        from the credential, so they are user-controlled) and inserts a
        ``--`` end-of-options terminator before the destination. Without
        that, a username of ``-oProxyCommand=...`` is host RCE. The
        minimal env denies a stray ProxyCommand access to Django secrets.

        ``runner`` is an injectable subprocess.run seam for the security
        regression test.

        Returns:
            (success, error_message)
        """
        ssh_key_path = self.config.remote_credential.private_key_path

        try:
            cmd = ssh_probe_argv(
                ssh_port=self.config.ssh_port,
                ssh_key=ssh_key_path,
                ssh_user=self.config.ssh_username,
                ssh_host=self.config.ssh_host,
                host_key=self.config.remote_credential.host_key,
                remote_command="echo OK",
            )
        except HostNotReached as refused:
            self._update_test_result(success=False)
            return False, told(refused)

        try:
            runner(
                cmd,
                capture_output=True,
                text=True,
                timeout=15,
                check=True,
                env=minimal_ssh_env(),
            )
            self._update_test_result(success=True)
            return True, None

        except subprocess.CalledProcessError as e:
            logger.warning("ssh for a project failed: %s", e.stderr)
            self._update_test_result(success=False)
            return False, ssh_failed(self.config.ssh_host, e.stderr)

        except subprocess.TimeoutExpired:
            self._update_test_result(success=False)
            return False, ssh_did_not_work(self.config.ssh_host)

        except Exception as e:
            logger.error(f"Unexpected test error: {str(e)}")
            return False, ssh_did_not_work(self.config.ssh_host)

    def _update_last_accessed(self):
        """Update last accessed timestamp."""
        self.config.last_accessed = timezone.now()
        self.config.save(update_fields=["last_accessed"])

    def _update_test_result(self, success: bool):
        """Update connection test result in database."""
        self.config.last_test_at = timezone.now()
        self.config.last_test_success = success
        self.config.save()


# EOF
