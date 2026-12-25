#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Remote Project Manager - Mount Management."""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING, Optional, Tuple

from django.utils import timezone

from apps.infra.project_app.ssh_host_key import key_options, ssh_failed
from apps.infra.project_app.ssh_safety import (
    HostNotReached,
    minimal_ssh_env,
    ssh_remote_target,
)
from config.data_roots import own_remote_root

from .failed_answer import ssh_did_not_work, told

if TYPE_CHECKING:
    from apps.infra.project_app.models import Project

logger = logging.getLogger(__name__)


class RemoteMountMixin:
    """Mixin for mount management operations."""

    project: "Project"
    config: any
    mount_point: Path

    def ensure_mounted(self) -> Tuple[bool, Optional[str]]:
        """
        Ensure remote filesystem is mounted (mount if not already).

        Returns:
            (success, error_message)
        """
        # Health check if already mounted
        if self._is_mounted():
            try:
                self.mount_point.stat()
                self._update_last_accessed()
                logger.debug(f"Remote project {self.project.slug} already mounted")
                return True, None
            except OSError:
                # Mount is stale, remount
                logger.warning(f"Stale mount detected, remounting: {self.project.slug}")
                self.unmount()
                # Fall through to mount

        return self._mount()

    def _is_mounted(self) -> bool:
        """Check if filesystem is currently mounted."""
        if not self.mount_point.exists():
            return False

        cmd = ["mountpoint", "-q", str(self.mount_point)]
        result = subprocess.run(cmd, capture_output=True)
        is_mounted = result.returncode == 0

        # Update database state if different
        if is_mounted != self.config.is_mounted:
            self.config.is_mounted = is_mounted
            self.config.save(update_fields=["is_mounted"])

        return is_mounted

    def _mount(self, runner=subprocess.run) -> Tuple[bool, Optional[str]]:
        """Mount remote filesystem via SSHFS.

        SECURITY: the sshfs target is built by ssh_remote_target, which
        VALIDATES ssh_username / ssh_host / remote_path before they become
        sshfs's FIRST POSITIONAL argument. sshfs offers no reliable ``--``
        terminator there, so validation is the whole defense: an unchecked
        ``-oProxyCommand=...`` username would be host RCE. This path is
        reached on every remote-project file operation via
        ProjectServiceManager.get_project_path() and from celery tasks.

        ``runner`` is an injectable subprocess.run seam for the security
        regression test.
        """
        # Create mount point
        try:
            if own_remote_root(make=True) is None:
                raise PermissionError("the folder of the mounts is not the Hub's own")
            self.mount_point.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            return False, f"Failed to create mount point: {str(e)}"

        # Get SSH key
        ssh_key_path = self.config.remote_credential.private_key_path
        if not Path(ssh_key_path).exists():
            return False, f"SSH key not found: {ssh_key_path}"

        # SSHFS mount command (validated target — see docstring)
        try:
            remote_target = ssh_remote_target(
                self.config.ssh_username,
                self.config.ssh_host,
                self.config.remote_path,
                ssh_port=self.config.ssh_port,
            )
            identity = key_options(
                self.config.ssh_host, self.config.remote_credential.host_key
            )
        except HostNotReached as refused:
            return False, told(refused)

        cmd = self._build_sshfs_command(remote_target, ssh_key_path, identity)

        try:
            runner(
                cmd,
                capture_output=True,
                text=True,
                timeout=30,
                check=True,
                env=minimal_ssh_env(),
            )
            self._update_mount_state(remote_target)
            return True, None

        except subprocess.CalledProcessError as e:
            logger.error("sshfs for a project failed: %s", e.stderr)
            return False, ssh_failed(self.config.ssh_host, e.stderr)

        except subprocess.TimeoutExpired:
            return False, ssh_did_not_work(self.config.ssh_host)

        except Exception as e:
            logger.error(f"Unexpected mount error: {str(e)}")
            return False, ssh_did_not_work(self.config.ssh_host)

    def _build_sshfs_command(
        self, remote_target: str, ssh_key_path: str, identity: list
    ) -> list:
        """Build SSHFS mount command with options."""
        return [
            "sshfs",
            remote_target,
            str(self.mount_point),
            "-p",
            str(self.config.ssh_port),
            "-F",
            "/dev/null",
            "-o",
            f"IdentityFile={ssh_key_path}",
            "-o",
            "IdentitiesOnly=yes",
            "-o",
            "IdentityAgent=none",
            *identity,
            "-o",
            "ConnectTimeout=15",
            "-o",
            "ServerAliveInterval=15",
            "-o",
            "ServerAliveCountMax=3",
            "-o",
            "reconnect",
            "-o",
            "cache_timeout=20",
            "-o",
            "entry_timeout=20",
            "-o",
            "attr_timeout=20",
            "-o",
            "kernel_cache",
            "-o",
            "auto_cache",
            "-o",
            "direct_io",
            "-o",
            "Compression=yes",
            "-o",
            "allow_other",
            "-o",
            "default_permissions",
        ]

    def _update_mount_state(self, remote_target: str):
        """Update database after successful mount."""
        self.config.is_mounted = True
        self.config.mount_point = str(self.mount_point)
        self.config.mounted_at = timezone.now()
        self.config.last_accessed = timezone.now()
        self.config.save()
        logger.info(
            f"Mounted remote project: {self.project.owner.username}/{self.project.slug} "
            f"-> {remote_target}"
        )

    def unmount(self) -> Tuple[bool, Optional[str]]:
        """Unmount remote filesystem."""
        if not self._is_mounted():
            return True, None

        cmd = ["fusermount", "-u", str(self.mount_point)]

        try:
            subprocess.run(cmd, check=True, timeout=10, capture_output=True)
            self._update_unmount_state()
            return True, None

        except subprocess.CalledProcessError as e:
            error_msg = (
                f"Unmount failed: {e.stderr.decode() if e.stderr else 'Unknown error'}"
            )
            logger.error(error_msg)
            return False, error_msg

        except Exception as e:
            logger.error(f"Unexpected unmount error: {str(e)}")
            return False, f"Unmount failed: {str(e)}"

    def _update_unmount_state(self):
        """Update database after successful unmount."""
        self.config.is_mounted = False
        self.config.mount_point = None
        self.config.save()

        try:
            self.mount_point.rmdir()
        except OSError:
            pass  # Directory not empty or doesn't exist

        logger.info(f"Unmounted remote project: {self.project.slug}")


# EOF
