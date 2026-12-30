"""What a person is told when something did not work.

Never the exception's own text: it may hold paths of the server or other parts
of a stack trace. That belongs in the log, and the view writes it there.

The sentences below are translated when the answer is made, so they follow the
language of the request. ``JsonResponse`` and REST framework turn them into
text; anywhere else wrap them in ``str()``.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.http import Http404, JsonResponse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

NO_PERMISSION = gettext_lazy("You do not have permission to do this.")
SIGN_IN_FIRST = gettext_lazy("Please sign in first.")
UNREADABLE_REQUEST = gettext_lazy(
    "The request could not be read. Reload the page and try again."
)
INCOMPLETE_REQUEST = gettext_lazy(
    "Something is missing in the request. Reload the page and try again."
)
NOT_FOUND = gettext_lazy("This was not found. It may have been moved or deleted.")
PROJECT_NOT_FOUND = gettext_lazy("This project was not found.")
PROJECT_FOLDER_NOT_FOUND = gettext_lazy("The files of this project were not found.")
NO_PROJECT_SELECTED = gettext_lazy("Choose a project first.")
FILE_NOT_FOUND = gettext_lazy("This file was not found.")
FOLDER_NOT_FOUND = gettext_lazy("This folder was not found.")
NOT_A_FILE = gettext_lazy("This is a folder, not a file.")
NOT_A_TEXT_FILE = gettext_lazy("This is not a text file, so it cannot be edited here.")
FILE_NOT_READABLE = gettext_lazy("This file could not be read.")
PATH_NOT_ALLOWED = gettext_lazy("This path cannot be used in this project.")
NAME_TAKEN = gettext_lazy("This name is taken already. Choose another name.")
NO_FILE_CHOSEN = gettext_lazy("Choose a file first.")
TITLE_NEEDED = gettext_lazy("Give it a title first.")
TITLE_TAKEN = gettext_lazy("A notebook with this title exists already.")
NOTEBOOK_NOT_FOUND = gettext_lazy("This notebook was not found.")
JOB_NOT_FOUND = gettext_lazy("This job was not found.")
SESSION_NOT_FOUND = gettext_lazy("This conversation was not found.")
APP_NOT_FOUND = gettext_lazy("This app was not found.")
TOOK_TOO_LONG = gettext_lazy("This took too long and was stopped. Please try again.")


def did_not_work() -> str:
    """The sentence for everything we did not expect."""
    return _("This did not work. Please try again, and tell us if it happens again.")


def told(exc: BaseException) -> str:
    """What to say about *exc*: its own words only when they were written for people.

    A ``ValidationError`` is written for them (a key in a public project is one).
    """
    if isinstance(exc, ValidationError):
        return " ".join(exc.messages)
    if isinstance(exc, Http404):
        return str(NOT_FOUND)
    return did_not_work()


def ssh_did_not_work(host: str) -> str:
    """An SSH connection to the user's own computer failed."""
    return _(
        "The connection to %(host)s did not work. Check the host, the port, the "
        "user name, and the key or password."
    ) % {"host": host}


def ssh_key_needed(host: str) -> str:
    """The computer's key was never looked at."""
    return _(
        "The key of %(host)s is not known yet. Test the connection on the page "
        "Remote Credentials first. It shows the key."
    ) % {"host": host}


def ssh_key_changed(host: str) -> str:
    """The computer shows another key than the stored one."""
    return _(
        "%(host)s shows another key than the one stored for it, so nothing was "
        "sent. If the computer was set up anew, renew its key on the page Remote "
        "Credentials. Otherwise do not connect, and ask its administrator."
    ) % {"host": host}


def failed_json() -> JsonResponse:
    """The 500 of a JSON view. The view itself logs what happened."""
    return JsonResponse({"success": False, "error": did_not_work()}, status=500)


__all__ = [
    "APP_NOT_FOUND",
    "FILE_NOT_FOUND",
    "FILE_NOT_READABLE",
    "FOLDER_NOT_FOUND",
    "INCOMPLETE_REQUEST",
    "JOB_NOT_FOUND",
    "NAME_TAKEN",
    "NOTEBOOK_NOT_FOUND",
    "NOT_A_FILE",
    "NOT_A_TEXT_FILE",
    "NOT_FOUND",
    "NO_FILE_CHOSEN",
    "NO_PERMISSION",
    "NO_PROJECT_SELECTED",
    "PATH_NOT_ALLOWED",
    "PROJECT_FOLDER_NOT_FOUND",
    "PROJECT_NOT_FOUND",
    "SESSION_NOT_FOUND",
    "SIGN_IN_FIRST",
    "TITLE_NEEDED",
    "TITLE_TAKEN",
    "TOOK_TOO_LONG",
    "UNREADABLE_REQUEST",
    "did_not_work",
    "failed_json",
    "ssh_did_not_work",
    "ssh_key_changed",
    "ssh_key_needed",
    "told",
]


# EOF
