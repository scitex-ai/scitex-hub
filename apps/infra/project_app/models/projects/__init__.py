"""
Projects module - Project collaboration models (watch, star, fork, invitation)
"""

from .collaboration import (
    ProjectWatch,
    ProjectStar,
    ProjectFork,
    ProjectInvitation,
)
from .guest import GuestAccessEvent, GuestInvite

__all__ = [
    "ProjectWatch",
    "ProjectStar",
    "ProjectFork",
    "ProjectInvitation",
    "GuestInvite",
    "GuestAccessEvent",
]
