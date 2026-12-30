"""
Per-user Linux account bookkeeping inside the hub container.

Each Django user has a deterministic in-container UID (100000 + user.pk) and a
data directory ``data/users/<username>/``. The hub process owns that directory
and is the only identity that serves it; see ``ensure_user_data_dir`` for where
separation between hub users actually comes from.

User code does not run under these UIDs. It runs on the compute host under a
per-user compute uid issued by ``console_app.services.compute_identity`` and
started by the host execution helper.
"""

import logging
import os
import subprocess

from django.contrib.auth.models import User

from config.data_roots import user_data_dir

from . import unix_accounts

logger = logging.getLogger(__name__)

UID_BASE = 100_000
UID_MAX = 199_999


def get_unix_uid(user: User) -> int:
    """Return the deterministic Linux UID for a Django user (100000 + user.pk)."""
    uid = UID_BASE + user.pk
    if not (UID_BASE <= uid <= UID_MAX):
        raise ValueError(
            f"Computed UID {uid} for user {user.username} is outside the allowed "
            f"range {UID_BASE}–{UID_MAX}. Increase UID_MAX if needed."
        )
    return uid


def ensure_linux_accounts(users, etc=unix_accounts.ETC) -> dict[int, str]:
    """Make the missing accounts of all *users* in one go (at a container's start).

    Returns ``{user.pk: reason}`` for those who have none afterwards. Raises
    ``OSError`` when the password files (in *etc*) cannot be written at all.
    """
    failed, wanted, owners = {}, [], {}
    for user in users:
        try:
            name = _safe_unix_username(user.username)
            uid, home = get_unix_uid(user), _get_user_data_root_str(user)
        except ValueError as exc:  # no UID left, or a name that is no folder
            failed[user.pk] = str(exc)
            continue
        owners.setdefault(name, []).append(user.pk)
        wanted.append(unix_accounts.Account(name, uid, home))
    outcome = unix_accounts.add_missing(wanted, etc)
    for name, reason in outcome.failed.items():
        failed.update(dict.fromkeys(owners[name], reason))
    return failed


def ensure_linux_account(user: User) -> bool:
    """
    Create Linux user+group in the container if not already present.

    For one person, while the server runs. It takes root, which the production
    web server does not have: there it returns False. Programs are started with
    the numeric UID, so none runs under another identity without the account.

    Uses useradd/groupadd with the deterministic UID.  Safe to call
    repeatedly — exits cleanly if the account already exists.

    Returns True if the account was created or already existed, False on error.
    """
    uid = get_unix_uid(user)
    username = _safe_unix_username(user.username)

    try:
        # Check if user already exists
        result = subprocess.run(
            ["id", username], capture_output=True, text=True, timeout=10
        )
        if result.returncode == 0:
            return True  # already exists

        # Create group first (same GID as UID for simplicity)
        subprocess.run(
            ["groupadd", "--gid", str(uid), username],
            capture_output=True,
            timeout=10,
            check=False,  # May already exist — ignore error
        )

        # Create user with home dir set to their data root
        data_root = _get_user_data_root_str(user)
        subprocess.run(
            [
                "useradd",
                "--uid",
                str(uid),
                "--gid",
                str(uid),
                "--no-create-home",
                "--shell",
                "/bin/bash",
                "--home-dir",
                data_root,
                username,
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        logger.info("Created Linux account for %s (UID=%d)", user.username, uid)
        return True

    except subprocess.CalledProcessError as exc:
        logger.warning(
            "Failed to create Linux account for %s: %s %s",
            user.username,
            exc,
            (exc.stderr or "").strip(),
        )
        return False
    except Exception as exc:
        logger.warning(
            "Unexpected error creating Linux account for %s: %s", user.username, exc
        )
        return False


def ensure_user_data_dir(user: User) -> bool:
    """Create ``data/users/<username>/`` for the hub and check the hub can use it.

    The hub process owns every tenant directory. It creates the directory
    as itself and never changes ownership: a web process has no privilege to
    ``chown``, and a tenant directory owned by another uid locks the hub out
    of the data it serves (measured 2026-08-17: the one account whose
    directory was owned by ``100000 + pk`` with mode 700 returned HTTP 500 on
    every workspace page).

    Separation between hub users is therefore NOT a property of this
    directory's owner. It rests on two things:

    * the hub's own path containment (``filesystem/permissions.py``), since
      every hub request runs as the one hub uid, and
    * the host execution helper (``deployment/host-setup/jupyter-helper``),
      which runs user code under a per-user compute uid and grants that uid
      one project through a project group and ACL. Ownership and ACL changes
      under the data root belong to that helper, which runs as root with a
      closed interface; nothing in the hub calls ``chown``.

    An existing directory is left exactly as it is (owner, mode, ACL).
    Returns True when the directory exists and this process can read, write
    and traverse it; False, with an ERROR naming the path and both uids, when
    it cannot. Safe to call repeatedly.
    """
    from apps.infra.accounts_app.services.home_guard import home_refusal_reason

    reason = home_refusal_reason(user.username)
    if reason:
        logger.warning("Not creating a data folder for %r: %s", user.username, reason)
        return False
    data_root = user_data_dir(user.username)

    try:
        data_root.mkdir(parents=True, exist_ok=True)
        owner_uid = data_root.stat().st_uid
        usable = os.access(data_root, os.R_OK | os.W_OK | os.X_OK)
    except OSError as exc:
        logger.error(
            "User data directory %s for %s is not usable by the hub "
            "(uid %d): %s. The hub does not change ownership; repair the "
            "directory on the host.",
            data_root,
            user.username,
            os.geteuid(),
            exc,
        )
        return False

    if not usable:
        logger.error(
            "User data directory %s for %s is owned by uid %d and is not "
            "readable, writable and traversable by the hub (uid %d). The hub "
            "does not change ownership; repair the directory on the host.",
            data_root,
            user.username,
            owner_uid,
            os.geteuid(),
        )
        return False
    return True


def run_as_user(
    uid: int,
    gid: int,
    command: str,
    cwd: str,
    env: dict,
) -> "subprocess.Popen[bytes]":
    """
    Run a shell command as the given uid/gid via setpriv.

    Privilege dropping:
    - Dev (root): setpriv works directly.
    - Prod (scitex, UID 1000): requires cap_setuid,cap_setgid on /usr/bin/setpriv.
      The Dockerfile sets: setcap 'cap_setuid,cap_setgid+eip' /usr/bin/setpriv

    Raises ValueError if uid is outside the allowed app range (defence-in-depth).
    Raises subprocess.SubprocessError / FileNotFoundError on exec failure.
    """
    if not (UID_BASE <= uid <= UID_MAX):
        raise ValueError(
            f"Refusing to setpriv to UID {uid}: outside allowed range "
            f"{UID_BASE}–{UID_MAX}"
        )

    return subprocess.Popen(
        [
            "setpriv",
            f"--reuid={uid}",
            f"--regid={gid}",
            "--clear-groups",
            "--",
            "bash",
            "-c",
            command,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        env=env,
    )


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _safe_unix_username(username: str) -> str:
    """Sanitize Django username to a valid POSIX username (max 32 chars, no @)."""
    sanitized = username.replace("@", "_at_").replace(" ", "_")
    return sanitized[:32]


def _get_user_data_root_str(user: User) -> str:
    return str(user_data_dir(user.username))
