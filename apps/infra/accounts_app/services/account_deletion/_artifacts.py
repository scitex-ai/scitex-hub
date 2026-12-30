"""Per-user artifacts: directories, credentials, sessions, Gitea, Clew store."""

from __future__ import annotations

import logging
import os
import shutil
import stat
from pathlib import Path
from typing import Callable, Optional

from django.conf import settings
from django.contrib.auth.models import User
from django.utils import timezone

from ._record import (
    ABSENT,
    OK,
)

logger = logging.getLogger(__name__)


def _safe_child(root: Path, name: str) -> Optional[Path]:
    """``root/name`` when ``name`` is one plain path segment, else None."""
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        return None
    return Path(root) / name


def user_artifact_dirs(username: str, user_id: int) -> list[Path]:
    """Every per-user directory the hub creates, existing or not.

    Name-keyed directories need ``username``, id-keyed ones a positive
    ``user_id``; an empty name or a zero id skips that family.
    """
    from apps.infra.project_app.services.filesystem.permissions import (
        get_user_data_root,
    )

    candidates: list[Optional[Path]] = []
    if username:
        # Canonical workspace jail: data/users/<username>/ (projects in proj/).
        users_root = get_user_data_root(User(username="x")).parent
        candidates.append(_safe_child(users_root, username))
        root = getattr(settings, "USER_DATA_ROOT", None)
        if root:
            extra = Path(root) if Path(root).name == "users" else Path(root) / "users"
            candidates.append(_safe_child(extra, username))
    if user_id and int(user_id) > 0:
        media = Path(settings.MEDIA_ROOT)
        candidates.append(_safe_child(media / "users", str(int(user_id))))
        candidates.append(_safe_child(media / "user_containers", str(int(user_id))))
    unique: list[Path] = []
    for path in candidates:
        if path is not None and path not in unique:
            unique.append(path)
    return unique


def _unlock_and_retry(func, path, _exc_info):
    """``shutil.rmtree`` onerror: make the parent writable once, then retry.

    A directory the user (or a tool) made read-only, e.g. mode 0555, blocks
    unlinking its entries even though the hub owns it.
    """
    parent = os.path.dirname(path)
    try:
        os.chmod(parent, 0o700)
        os.chmod(path, 0o700)
    except OSError:
        pass
    func(path)


def remove_tree_within(root: Path, path: Path) -> bool:
    """Remove ``path`` only if it is a real directory directly under ``root``.

    Raises ValueError, touching nothing, when ``path`` is a symlink, lies
    outside ``root`` once resolved, or is not a direct child of ``root``.
    Returns True when something was removed, False when nothing existed.
    """
    real_root = Path(root).resolve()
    candidate = real_root / Path(path).name
    if Path(path).parent.resolve() != real_root or Path(path).name in ("", ".", ".."):
        raise ValueError(f"refusing to remove {path}: outside {root}")
    try:
        mode = os.lstat(candidate).st_mode
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(mode):
        raise ValueError(f"refusing to remove {candidate}: it is a symlink")
    real_path = candidate.resolve()
    if not real_path.is_relative_to(real_root) or real_path == real_root:
        raise ValueError(f"refusing to remove {candidate}: outside {root}")
    if not stat.S_ISDIR(mode):
        raise ValueError(f"refusing to remove {candidate}: not a directory")
    shutil.rmtree(real_path, onerror=_unlock_and_retry)
    if real_path.exists():
        raise OSError(f"{real_path} still exists after removal")
    return True


def _remove_paths(paths) -> tuple[str, str]:
    removed = []
    for path in paths:
        if remove_tree_within(path.parent, path):
            removed.append(str(path))
    if not removed:
        return ABSENT, "no per-user directories"
    return OK, "removed " + ", ".join(removed)


def _remove_dirs(username: str, user_id: int) -> tuple[str, str]:
    if username and _safe_child(Path("/"), username) is None:
        raise ValueError("username is not a single path segment")
    return _remove_paths(user_artifact_dirs(username, user_id))


def remove_user_artifact_dirs(username: str, user_id: int) -> str:
    """Remove a deleted account's per-user directories again; what was removed.

    For work that ended after the account deletion and wrote into them (a
    project's background setup step). The same removal as the deletion's
    ``files`` step.
    """
    return _remove_dirs(username, user_id)[1]


def _delete_sessions(user_id: int) -> int:
    """Delete every session of ``user_id`` from the configured session store."""
    engine = settings.SESSION_ENGINE
    wanted = str(user_id)
    deleted = 0
    if engine.endswith((".db", ".cached_db")):
        from importlib import import_module

        from django.contrib.sessions.models import Session

        store = import_module(engine).SessionStore
        keys = [
            s.session_key
            for s in Session.objects.filter(expire_date__gt=timezone.now())
            if s.get_decoded().get("_auth_user_id") == wanted
        ]
        for key in keys:
            store(key).delete()  # cached_db: also evicts the cache copy
        Session.objects.filter(session_key__in=keys).delete()
        return len(keys)
    if engine.endswith(".cache"):
        from django.contrib.sessions.backends.cache import KEY_PREFIX
        from django.core.cache import caches

        cache = caches[settings.SESSION_CACHE_ALIAS]
        client_of = getattr(getattr(cache, "_cache", None), "get_client", None)
        if client_of is None:
            raise RuntimeError(
                f"cannot enumerate sessions in cache backend {type(cache).__name__}"
            )
        client = client_of(write=True)
        stem = cache.make_key(KEY_PREFIX)
        for raw in client.scan_iter(match=f"{stem}*"):
            full = raw.decode() if isinstance(raw, bytes) else raw
            key = KEY_PREFIX + full[len(stem) :]
            data = cache.get(key) or {}
            if isinstance(data, dict) and data.get("_auth_user_id") == wanted:
                cache.delete(key)
                deleted += 1
        return deleted
    raise RuntimeError(f"cannot enumerate sessions for SESSION_ENGINE={engine}")


def _revoke_credentials(user: User) -> dict:
    """Delete every credential that lets someone act as ``user``; counts by kind."""
    from allauth.mfa.models import Authenticator

    from apps.infra.accounts_app.models import APIKey, WorkspaceSSHKey

    counts = {
        "api_keys": APIKey.objects.filter(user=user).delete()[0],
        "ssh_keys": WorkspaceSSHKey.objects.filter(user=user).delete()[0],
        # Passkeys, authenticator app and recovery codes.
        "authenticators": Authenticator.objects.filter(user=user).delete()[0],
    }
    try:
        from apps.infra.public_app.models import APIKey as CloudAPIKey

        counts["cloud_api_keys"] = CloudAPIKey.objects.filter(user=user).delete()[0]
    except ImportError:  # pragma: no cover - app always installed in the hub
        pass
    try:
        from oauth2_provider.models import (
            get_access_token_model,
            get_grant_model,
            get_id_token_model,
            get_refresh_token_model,
        )

        oauth = 0
        for model in (
            get_refresh_token_model(),
            get_access_token_model(),
            get_id_token_model(),
            get_grant_model(),
        ):
            oauth += model.objects.filter(user=user).delete()[0]
        counts["oauth_tokens"] = oauth
    except ImportError:  # pragma: no cover
        pass
    try:
        from allauth.socialaccount.models import SocialAccount, SocialToken

        counts["social_tokens"] = SocialToken.objects.filter(
            account__user=user
        ).delete()[0]
        counts["social_accounts"] = SocialAccount.objects.filter(user=user).delete()[0]
    except ImportError:  # pragma: no cover
        pass
    return counts


def _default_gitea_client():
    from apps.infra.gitea_app.api_client import GiteaClient

    return GiteaClient()


def _purge_gitea(
    username: str, gitea_client_factory: Callable, account_id: Optional[int]
) -> tuple[str, str]:
    """Remove the person's account on the Git server: the one of ``account_id``.

    The name alone says nothing: an account of the same name can be somebody
    else's, with all their repositories.
    """
    from apps.infra.gitea_app.exceptions import GiteaAPIError

    if not username or account_id is None:
        return ABSENT, "no Git account recorded"
    client = gitea_client_factory()
    try:
        account = client.get_user(username)
        if account.get("id") != account_id:
            return ABSENT, "another Git account has this name; it stays"
        if account.get("is_admin"):
            return ABSENT, "an administrator of the Git server; it stays"
        client.delete_user(username, purge=True)
    except GiteaAPIError as exc:
        if exc.status_code == 404:
            return ABSENT, "no Gitea user"
        raise
    return OK, "Gitea user and repositories purged"


def _deprovision_store(tenant_ids: list[str]) -> tuple[str, str]:
    if not tenant_ids:
        return ABSENT, "no Clew store tenant"
    from apps.infra.project_app.services.project_store_provisioning import (
        deprovision_tenant,
    )

    removed = [str(t) for t in tenant_ids if deprovision_tenant(t)]
    if not removed:
        return ABSENT, "tenant namespace and login already gone"
    return OK, "dropped tenant " + ", ".join(removed)
