#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: "2025-11-29 04:54:30 (ywatanabe)"

"""
Project app signals - Refactored into modular structure.

This package provides Django signals for the project_app, including:
- Gitea repository creation and deletion
- Removal of a deleted project's working tree (after commit)
- Project initialization (cloning, writer structure, bibliography)
- Visibility synchronization between Django and Gitea

For backward compatibility, all signal handlers are imported and registered here.
"""

# Import signal handlers to register them
from .gitea_repository import create_gitea_repository, delete_gitea_repository
from .project_files import remove_project_working_tree
from .project_initialization import on_project_created_init_bibliography
from .visibility_sync import sync_project_visibility, track_visibility_change

__all__ = [
    "create_gitea_repository",
    "delete_gitea_repository",
    "on_project_created_init_bibliography",
    "remove_project_working_tree",
    "track_visibility_change",
    "sync_project_visibility",
]

# EOF
