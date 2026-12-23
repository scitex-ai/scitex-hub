"""Notifications on a user's devices. Any Hub feature calls :func:`notify_user`."""

from .notify import notify_user, push_ready

__all__ = ["notify_user", "push_ready"]
