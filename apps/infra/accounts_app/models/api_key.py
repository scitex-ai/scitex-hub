"""
API Key Models

APIKey - API keys for programmatic access to SciTeX Hub
"""

import hashlib
import hmac
import secrets

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class APIKeyLimitReached(Exception):
    """The user already holds ``max_api_keys`` live keys (quotas.PROJECT_QUOTAS).

    ``str()`` is the user-facing message; mint sites turn it into a 409 / a
    form error. Revoking or deleting a key frees a slot.
    """


class APIKey(models.Model):
    """API keys for programmatic access to SciTeX Hub"""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="api_keys")
    name = models.CharField(
        max_length=100, help_text="Descriptive name for this API key"
    )
    key_prefix = models.CharField(
        max_length=16,
        unique=True,
        help_text="Leading characters of the key (for display only)",
    )
    key_hash = models.CharField(
        max_length=64, unique=True, help_text="SHA256 hash of the full key"
    )

    # Permissions
    scopes = models.JSONField(
        default=list, help_text="List of allowed scopes/permissions"
    )

    # Usage tracking
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(
        null=True, blank=True, help_text="When this key expires (optional)"
    )

    # Status
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]
        db_table = "profile_app_apikey"

    def __str__(self):
        return f"{self.name} ({self.key_prefix}...)"

    @classmethod
    def live_count(cls, user) -> int:
        """Keys that still authenticate: active and not expired."""
        return (
            cls.objects.filter(user=user, is_active=True)
            .filter(
                models.Q(expires_at__isnull=True)
                | models.Q(expires_at__gt=timezone.now())
            )
            .count()
        )

    @classmethod
    def check_quota(cls, user) -> None:
        """Refuse a new key past ``max_api_keys`` (config/settings/quotas.py,
        per-user override in console_app.UserQuota)."""
        if cls.live_count(user) >= cls.key_limit(user):
            raise APIKeyLimitReached(cls.limit_message(user))

    @classmethod
    def key_limit(cls, user) -> int:
        from config.settings.quotas import get_user_quotas

        return int(get_user_quotas(user)["project"]["max_api_keys"])

    @classmethod
    def limit_message(cls, user) -> str:
        """The user-facing refusal text (mint sites send this, never ``str(exc)``)."""
        return (
            f"You already have {cls.key_limit(user)} active API keys, the limit. "
            "Revoke or delete one in Settings > API keys to create another."
        )

    @classmethod
    def generate_key(cls):
        """
        Generate a new API key.

        Returns:
            str: The full API key (scitex_xxxxx...)
        """
        # Generate 32 bytes = 64 hex characters
        random_bytes = secrets.token_bytes(32)
        key = random_bytes.hex()
        return f"scitex_{key}"

    @classmethod
    def hash_key(cls, key: str) -> str:
        """Hash an API key for storage."""
        return hashlib.sha256(key.encode()).hexdigest()

    @classmethod
    def create_key(cls, user, name, scopes=None, expires_at=None):
        """
        Create a new API key for a user.

        Args:
            user: User instance
            name: Name/description for the key
            scopes: List of permission scopes
            expires_at: Optional expiration datetime

        Returns:
            tuple: (APIKey instance, full_key_string)
        """
        if _is_guest(user):
            # Guests have no programmatic access at all (least authority).
            raise APIKeyLimitReached("Guest accounts cannot create API keys.")
        cls.check_quota(user)
        full_key = cls.generate_key()
        key_hash = cls.hash_key(full_key)
        # Display-only prefix. Must carry enough entropy of the random
        # portion to stay unique (unique=True); "scitex_" + 1 hex char only
        # yields 16 possible values and collides once >16 keys exist.
        # "scitex_" (7 chars) + 9 hex chars = 16-char prefix.
        key_prefix = full_key[:16]

        api_key = cls.objects.create(
            user=user,
            name=name,
            key_prefix=key_prefix,
            key_hash=key_hash,
            scopes=scopes or [],
            expires_at=expires_at,
        )

        return api_key, full_key

    def verify_key(self, key: str) -> bool:
        """Verify if a provided key matches this API key (constant time)."""
        return hmac.compare_digest(self.key_hash, self.hash_key(key))

    def is_valid(self):
        """Check account status, key status and expiration."""
        if not self.is_active or not self.user.is_active:
            return False
        if _is_guest(self.user):
            return False
        if self.expires_at and self.expires_at <= timezone.now():
            return False
        return True

    def has_scope(self, scope: str) -> bool:
        """Check if key has a specific scope/permission."""
        return scope in self.scopes or "*" in self.scopes


def _is_guest(user) -> bool:
    from apps.infra.project_app.services.guest_access import is_guest

    return is_guest(user)
