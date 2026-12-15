#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gitea API Client - User Operations

This module provides user-related operations for the Gitea REST API.
"""

from typing import Dict, List

from .base import path_segment


class UserOperationsMixin:
    """Mixin class for user-related operations"""

    def get_current_user(self) -> Dict:
        """Get current authenticated user info"""
        response = self._request("GET", "/user")
        return response.json()

    def get_user(self, username: str) -> Dict:
        """
        Get a user by username.

        Args:
            username: Username to look up

        Returns:
            User object
        """
        response = self._request("GET", f"/users/{path_segment(username)}")
        return response.json()

    def create_user(
        self,
        username: str,
        email: str,
        password: str,
        must_change_password: bool = False,
    ) -> Dict:
        """
        Create a new user (requires admin token).

        Args:
            username: Username
            email: Email address
            password: Initial password
            must_change_password: Force password change on first login

        Returns:
            Created user object
        """
        data = {
            "username": username,
            "email": email,
            "password": password,
            "must_change_password": must_change_password,
        }
        response = self._request("POST", "/admin/users", json=data)
        return response.json()

    def user_exists(self, username: str) -> bool:
        """
        Check if a user exists.

        Args:
            username: Username to check

        Returns:
            True if user exists, False otherwise
        """
        from ..exceptions import GiteaAPIError

        try:
            self._request("GET", f"/users/{path_segment(username)}")
            return True
        except GiteaAPIError:
            return False

    def delete_user(self, username: str, purge: bool = True) -> bool:
        """
        Delete a Gitea user (requires admin token).

        Gitea refuses to delete a user who still owns repositories unless
        ``purge`` is set; with it, the user's repositories, keys and
        memberships go too. Account deletion needs purge, otherwise every
        user with a project kept their Gitea account and repos.

        Args:
            username: Username to delete
            purge: Also remove the user's repositories and memberships

        Returns:
            True if successful
        """
        params = {"purge": "true"} if purge else None
        self._request("DELETE", f"/admin/users/{path_segment(username)}", params=params)
        return True

    def list_users_admin(self, page_size: int = 50) -> List[Dict]:
        """Every Gitea user account, all pages (requires admin token)."""
        users: List[Dict] = []
        page = 1
        while True:
            batch = self._request(
                "GET", "/admin/users", params={"page": page, "limit": page_size}
            ).json()
            if not batch:
                return users
            users.extend(batch)
            if len(batch) < page_size:
                return users
            page += 1


# EOF
