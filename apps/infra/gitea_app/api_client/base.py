#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gitea API Client - Base Client and Utilities

This module provides the base client class and utility functions
for interacting with the Gitea REST API.
"""

import re
from typing import Dict
from urllib.parse import quote

import requests
from django.conf import settings

from ..exceptions import GiteaAPIError


def path_segment(value) -> str:
    """Percent-encode ONE URL path segment (SSRF guard, py/partial-ssrf).

    Caller-supplied values (org/repo/usernames, ids) are interpolated
    into API endpoints; without encoding, a crafted segment
    ("../admin/...", "?", "#") reaches arbitrary Gitea API endpoints
    with the server's token. safe="" also encodes "/", so no separator
    survives. Empty and dot-only segments fail loud.
    """
    text = str(value)
    if not text or text in (".", ".."):
        raise GiteaAPIError(f"Invalid URL path segment: {text!r}")
    return quote(text, safe="")


def repo_path(value) -> str:
    """Percent-encode an in-repository file path, keeping "/" separators.

    Each segment goes through path_segment, so empty, "." and ".."
    segments (traversal) fail loud instead of escaping the repo route.
    """
    text = str(value)
    if not text:
        raise GiteaAPIError("Empty repository file path")
    return "/".join(path_segment(seg) for seg in text.split("/"))


def convert_git_url_to_https(git_url: str) -> str:
    """
    Convert Git URL to HTTPS format (required for Gitea migration API)

    Supports:
    - SSH: git@github.com:user/repo.git → https://github.com/user/repo
    - HTTPS: https://github.com/user/repo.git → https://github.com/user/repo
    - HTTPS (no .git): https://github.com/user/repo → https://github.com/user/repo

    Args:
        git_url: Git URL in any format

    Returns:
        HTTPS URL without .git suffix
    """
    git_url = git_url.strip()

    # Pattern 1: SSH format (git@host:user/repo.git)
    ssh_pattern = r"git@([^:]+):(.+?)(?:\.git)?$"
    match = re.match(ssh_pattern, git_url)
    if match:
        host = match.group(1)
        path = match.group(2)
        return f"https://{host}/{path}"

    # Pattern 2: HTTPS format - just remove .git if present
    if git_url.startswith("https://") or git_url.startswith("http://"):
        return git_url.rstrip(".git")

    # If no match, return as-is (might be already correct)
    return git_url


class BaseGiteaClient:
    """
    Base client for interacting with Gitea REST API

    Documentation: https://docs.gitea.io/en-us/api-usage/
    """

    def __init__(self, base_url: str = None, token: str = None, transport=None):
        """
        Initialize Gitea client

        Args:
            base_url: Gitea instance URL (defaults to settings.GITEA_URL)
            token: API token (defaults to settings.GITEA_TOKEN)
            transport: HTTP callable with the requests.request signature
                (injectable for tests; defaults to requests.request)
        """
        self.base_url = base_url or settings.GITEA_URL
        self.api_url = f"{self.base_url}/api/v1"
        self.token = token or settings.GITEA_TOKEN
        self._transport = transport

        if not self.token:
            raise GiteaAPIError("Gitea API token not configured")

    def _get_headers(self, extra_headers: Dict = None) -> Dict:
        """Build request headers with authentication"""
        headers = {
            "Authorization": f"token {self.token}",
            "Content-Type": "application/json",
        }
        if extra_headers:
            headers.update(extra_headers)
        return headers

    def _request(self, method: str, endpoint: str, **kwargs) -> requests.Response:
        """
        Make HTTP request to Gitea API

        Args:
            method: HTTP method (GET, POST, PUT, DELETE)
            endpoint: API endpoint (e.g., '/user/repos')
            **kwargs: Additional arguments for requests

        Returns:
            Response object

        Raises:
            GiteaAPIError: If request fails
        """
        # Choke-point SSRF guard (CodeQL py/partial-ssrf): every mixin
        # funnels through here and endpoint segments carry caller data.
        # Only a root-relative API path may pass — absolute URLs,
        # scheme-relative "//", traversal and query/fragment smuggling
        # all fail loud BEFORE any network I/O.
        if (
            not endpoint.startswith("/")
            or "://" in endpoint
            or "?" in endpoint
            or "#" in endpoint
            or any(seg in ("", ".", "..") for seg in endpoint[1:].split("/"))
        ):
            raise GiteaAPIError(f"Refusing unsafe Gitea API endpoint: {endpoint!r}")

        url = f"{self.api_url}{endpoint}"
        headers = self._get_headers(kwargs.pop("headers", None))
        # A wedged Gitea must not hang callers forever; an explicit
        # caller timeout still wins over this default.
        kwargs.setdefault("timeout", 10)
        # A renamed repository is forwarded from its old name. A question may
        # follow that; a change must reach the name it was made for, or nothing.
        changes = method.upper() not in ("GET", "HEAD")
        if changes:
            kwargs["allow_redirects"] = False
        # Resolved at call time so an injected transport wins and the
        # default stays the live requests.request.
        transport = self._transport if self._transport is not None else requests.request

        try:
            response = transport(method=method, url=url, headers=headers, **kwargs)
            response.raise_for_status()
            if changes and 300 <= response.status_code < 400:
                raise GiteaAPIError(
                    "not found: the name now leads to another repository",
                    status_code=404,
                )
            return response
        except requests.HTTPError:
            # Parse error message from Gitea response
            error_msg = f"Gitea API error ({response.status_code})"
            try:
                error_data = response.json()
                if "message" in error_data:
                    error_msg = error_data["message"]
            except (ValueError, requests.RequestException):
                # JSON parsing failed, use response text instead
                if response.text:
                    error_msg = response.text[:200]

            raise GiteaAPIError(
                error_msg, status_code=response.status_code
            ) from None
        except requests.RequestException as e:
            raise GiteaAPIError(f"Request failed: {e}") from e


# EOF
