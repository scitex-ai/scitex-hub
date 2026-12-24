#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Project Create TRIP View

Create TRIP projects with on-demand SSH access (no mount, no local copy).
Inspired by Emacs TRAMP — Transparent Remote Interaction Protocols.
"""

import logging
from pathlib import Path

import paramiko
from django.contrib import messages
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext, gettext_noop

from apps.infra.project_app.services.failed_answer import ssh_did_not_work, told

from ...models import Project, RemoteCredential
from ...services.return_to_app import return_address
from ...ssh_safety import remote_directory_check, validate_remote_path
from .create_helpers import report_creation_failure

logger = logging.getLogger(__name__)


def create_trip_project(request, name, description, remote_credential_id, remote_path):
    """
    Create a TRIP project (on-demand SSH, no mount, no local copy).

    Args:
        request: HTTP request
        name: Project name
        description: Project description
        remote_credential_id: ID of RemoteCredential to use
        remote_path: Absolute path on remote system
    """
    if not all([name, remote_credential_id, remote_path]):
        messages.error(request, gettext("All fields are required for TRIP projects"))
        return redirect("project_create")

    # remote_path reaches a remote shell, as in create_remote.py. Reject shell
    # metacharacters BEFORE that. Fail loud.
    from django.core.exceptions import ValidationError

    try:
        validate_remote_path(remote_path)
    except ValidationError as exc:
        messages.error(request, "; ".join(exc.messages))
        return redirect("project_create")

    # Get remote credential
    try:
        credential = RemoteCredential.objects.get(
            id=remote_credential_id, user=request.user
        )
    except RemoteCredential.DoesNotExist:
        messages.error(request, gettext("Invalid remote credential selected"))
        return redirect("project_create")

    # Validate project name
    is_valid, error_message = Project.validate_repository_name(name)
    if not is_valid:
        messages.error(request, error_message)
        return redirect("project_create")

    # Check uniqueness
    if Project.objects.filter(name=name, owner=request.user).exists():
        messages.error(
            request,
            gettext(
                'You already have a project named "%(name)s". Please choose a different name.'
            )
            % {"name": name},
        )
        return redirect("project_create")

    # Generate slug
    slug = Project.generate_unique_slug(name, owner=request.user)

    # Test SSH connection via paramiko
    if not _test_trip_connection(request, credential, remote_path):
        return redirect("project_create")

    # Create project + config
    return _create_trip_project_db(
        request, name, description, credential, remote_path, slug
    )


def _test_trip_connection(request, credential, remote_path):
    """
    Test SSH connection via paramiko.

    Returns True if successful, False otherwise.
    """
    logger.info("Testing TRIP SSH connection via paramiko")

    try:
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        client.connect(
            hostname=credential.ssh_host,
            port=credential.ssh_port,
            username=credential.ssh_username,
            key_filename=credential.private_key_path,
            timeout=10,
        )

        # Test if remote path exists
        stdin, stdout, stderr = client.exec_command(remote_directory_check(remote_path))
        result = stdout.read().decode().strip()

        if result == "NOT_FOUND":
            messages.warning(
                request,
                format_html(
                    gettext(
                        "Remote directory not found: <code>{path}</code><br>"
                        "It will be accessible once created on the remote system."
                    ),
                    path=remote_path,
                ),
            )

        client.close()
        return True

    except paramiko.AuthenticationException:
        messages.error(
            request,
            gettext(
                "SSH authentication failed to %(username)s@%(host)s using key: %(path)s. Ensure the public key is in the remote ~/.ssh/authorized_keys."
            )
            % {
                "username": credential.ssh_username,
                "host": credential.ssh_host,
                "path": Path(credential.private_key_path).name,
            },
        )
        return False
    except TimeoutError:
        messages.error(
            request,
            gettext(
                "SSH connection timeout to %(host)s:%(port)s. Check your network and remote host."
            )
            % {"host": credential.ssh_host, "port": credential.ssh_port},
        )
        return False
    except (paramiko.SSHException, OSError):
        logger.warning("ssh for a new project failed", exc_info=True)
        messages.error(request, ssh_did_not_work(credential.ssh_host))
        return False
    except Exception as e:
        logger.exception("_test_trip_connection failed")
        messages.error(request, told(e))
        return False


def _create_trip_project_db(request, name, description, credential, remote_path, slug):
    """Create TRIP project in database."""
    try:
        from ...models import RemoteProjectConfig

        project = Project.objects.create(
            name=name,
            slug=slug,
            description=description,
            owner=request.user,
            project_type="remote",
            visibility="private",
        )

        RemoteProjectConfig.objects.create(
            project=project,
            ssh_host=credential.ssh_host,
            ssh_port=credential.ssh_port,
            ssh_username=credential.ssh_username,
            remote_credential=credential,
            remote_path=remote_path,
            connection_mode="trip",
        )

        # Update credential last used timestamp
        credential.last_used_at = timezone.now()
        credential.save()

        logger.info(
            f"TRIP project created: {request.user.username}/{slug} "
            f"-> {credential.ssh_username}@{credential.ssh_host}:{remote_path}"
        )

        messages.success(
            request,
            format_html(
                gettext(
                    'TRIP project "{name}" created!<br>SSH: {username}@{host}:{path}'
                ),
                name=name,
                username=credential.ssh_username,
                host=credential.ssh_host,
                path=remote_path,
            ),
        )

        back = return_address(request, project)
        if back:
            return redirect(back)
        return redirect(
            "project_app:detail",
            username=request.user.username,
            slug=slug,
        )

    except Exception as e:
        report_creation_failure(
            request, gettext_noop("Failed to create the TRIP project."), e
        )
        return redirect("project_create")


# EOF
