"""Which account of the Git server is a person's own: the recorded one, by its id.

A name says nothing about that. An account or an organisation can be there before
a person of that name signs up, and the Hub acts on the Git server with its own
rights: taking the name for the person handed over somebody else's repositories.

So the id is written down when the Hub makes the account, and everything done in
a person's name asks :func:`login_of` first. An administrator of the Git server
is nobody's account here, unless the operation confirmed it by hand.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

from django.contrib.auth.models import User

from ..api_client import GiteaClient
from ..exceptions import GiteaAPIError, GiteaUserCreationError

logger = logging.getLogger(__name__)


class NotOwnAccount(GiteaUserCreationError):
    """The Git server's account of this name is not recorded as the person's."""


def found(client, name: str) -> Optional[Dict]:
    """The account or organisation of this name, ``None`` when there is none.

    No answer is an error, never "there is none".
    """
    try:
        return client.get_user(name)
    except GiteaAPIError as error:
        if error.status_code == 404:
            return None
        raise


def recorded_id(user: User) -> Optional[int]:
    """The id of the account the Hub made for ``user``."""
    from ..models import GitAccount

    return (
        GitAccount.objects.filter(user=user)
        .values_list("account_id", flat=True)
        .first()
    )


def record(user: User, account: Dict) -> None:
    """Write down that ``account`` is the person's own."""
    from ..models import GitAccount

    GitAccount.objects.create(user=user, account_id=account["id"])


def login_of(user: User, client=None) -> str:
    """The person's name on the Git server; :class:`NotOwnAccount` if not theirs."""
    from ..models import GitAccount

    own = GitAccount.objects.filter(user=user).first()
    if own is None:
        raise NotOwnAccount(user.username, "no account is recorded")
    account = found(client or GiteaClient(), user.username)
    if account is None:
        raise NotOwnAccount(user.username, "the recorded account is gone")
    if account.get("id") != own.account_id:
        raise NotOwnAccount(user.username, "another account has this name")
    if account.get("is_admin") and not own.administrator_confirmed:
        raise NotOwnAccount(user.username, "it is an administrator")
    return account["login"]


def is_own(user: User, client=None) -> bool:
    """Whether the person has a recorded account under this name now."""
    try:
        login_of(user, client)
    except GiteaAPIError as error:
        logger.warning("Git account of %s not used: %s", user.pk, error)
        return False
    return True


def ensure(user: User, client, password: str) -> None:
    """Make the person's account, or make sure that the recorded one is there.

    What the Hub did not make for this person is never theirs.
    """
    if recorded_id(user) is not None:
        login_of(user, client)
        return
    if found(client, user.username) is not None:
        raise NotOwnAccount(user.username, "the name is taken on the Git server")
    asked = datetime.now(timezone.utc)
    try:
        account = client.create_user(
            username=user.username,
            email=user.email,
            password=password,
            must_change_password=False,
        )
    except GiteaAPIError as error:
        if error.status_code is not None and error.status_code < 500:
            raise
        # The server gave no answer: it may have made the account all the same.
        account = found(client, user.username)
        if account is None or not _made_now(account, user, asked):
            raise error
    record(user, account)


def _made_now(account: Dict, user: User, asked: datetime) -> bool:
    try:
        made = datetime.fromisoformat(str(account["created"]).replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return False
    same = (account.get("email") or "").lower() == (user.email or "").lower() != ""
    return same and made >= asked - timedelta(seconds=1)


def name_is_taken(name: str) -> bool:
    """Whether the Git server has an account or organisation of this name.

    For somebody who chooses a name. Without an answer it is not taken: the
    account made later would not be theirs (:func:`ensure`).
    """
    from django.conf import settings

    if not getattr(settings, "GITEA_TOKEN", ""):
        return False
    try:
        return found(GiteaClient(), name) is not None
    except Exception as error:  # noqa: BLE001 - signing up must not depend on it
        logger.warning("The Git server was not asked about a name: %s", error)
        return False


# EOF
