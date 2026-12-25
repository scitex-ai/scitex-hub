"""Git's own words, turned into a sentence that helps.

What git writes when it fails holds paths of the server and addresses inside
our network, and it is written for someone at a terminal. It goes to the log;
the person reads one of the sentences below.
"""

from __future__ import annotations

import logging
import re

from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop

from .failed_answer import TOOK_TOO_LONG
from .key_findings import answer_hint

logger = logging.getLogger(__name__)

#: For the environment of a git command whose output :func:`git_failed` reads.
GIT_IN_ENGLISH = {"LC_ALL": "C.UTF-8", "LANGUAGE": ""}

_KEY = gettext_noop(
    "Not sent: the commits bring a key into a public project, where everyone "
    "could read it. Make a new key at the service, take this one out of the "
    "commits, and push again."
)

#: The first pattern that is found wins, so the special ones come first.
_CASES = (
    (r"brings a key into a public project", _KEY),
    (r"the Hub does not open this repository",
     gettext_noop("The Hub does not open this project's Git repository, because "
                  "parts of it lie outside the project or have an unknown form. "
                  "Its files are not affected. To get the history from the Git "
                  'server again, open "Project Health" in your settings and choose '
                  '"Sync Project".')),
    (r"the Hub has no recorded Git account of the owner",
     gettext_noop("The owner of this project has no recorded account on the Git "
                  "server, so nothing was sent or fetched. Please contact us.")),
    (r"the Hub does not send to this address",
     gettext_noop("The Hub exchanges commits only with this project's own "
                  "repository here. For another address use the terminal.")),
    (r"nothing (added )?to commit|no changes added to commit",
     gettext_noop("There is nothing to commit: no file has changed.")),
    (r"^CONFLICT|merge conflict|unmerged|you have not concluded your merge|"
     r"needs merge|resolve your current index",
     gettext_noop(
         "The same place was changed on both sides, and Git cannot choose (a "
         "conflict). Open the files, keep what is right, stage them, and commit.")),
    (r"would be overwritten by|local changes to the following files",
     gettext_noop(
         "You have changes here that would be lost. Commit or discard them "
         "first, then try again.")),
    (r"not possible to fast-forward|diverg",
     gettext_noop(
         "There are new commits both here and on the Git server, so they must be "
         "joined. In the project terminal, run: git pull --no-rebase. Then push.")),
    (r"non-fast-forward|fetch first|tip of your current branch is behind",
     gettext_noop("The Git server has newer commits. Pull first, then push again.")),
    (r"does not have any commits yet|bad revision 'HEAD'|argument 'HEAD'|"
     r"resolve '?HEAD'?|src refspec HEAD|invalid reference: HEAD",
     gettext_noop("There is no commit in this project yet.")),
    (r"identity unknown|tell me who you are|empty ident name|auto-detect email",
     gettext_noop(
         "Git does not know who makes this commit. Add your name and e-mail "
         "address in your account settings, then commit again.")),
    (r"\.lock': file exists|another git process",
     gettext_noop(
         "Git is busy with another change in this project. Wait a moment, then "
         "try again.")),
    (r"no space left|quota exceeded",
     gettext_noop("There is no space left. Delete something, then try again.")),
    (r"ignored by one of your \.gitignore",
     gettext_noop(
         "Git leaves this file out, because it is on the ignore list "
         "(.gitignore) of the project.")),
    (r"no tracking information|couldn't find remote ref|no upstream",
     gettext_noop("This branch is not on the Git server yet. Push it first.")),
    (r"not currently on a branch|not on a branch",
     gettext_noop("The project is not on a branch. Choose a branch first.")),
    (r"no configured push destination|no such remote|"
     r"'origin' does not appear to be a git repository",
     gettext_noop("This project is not connected to a repository on the Git server.")),
    (r"authentication failed|could not read (username|password)|"
     r"permission denied \(|returned error: 40[13]|protected branch|"
     r"pre-receive hook declined|access denied",
     gettext_noop(
         "The Git server did not allow this. Check that you may write to this "
         "repository and this branch.")),
    (r"repository '.*' not found|returned error: 404|repository not found",
     gettext_noop("The repository was not found on the Git server.")),
    (r"could not resolve host|failed to connect|connection (refused|timed out|reset)|"
     r"unable to access|unable to connect|could not read from remote|"
     r"remote end hung up|early eof",
     gettext_noop(
         "The Git server cannot be reached now. Please try again in a few "
         "minutes.")),
    (r"permission denied|insufficient permission|unable to (create|unlink|write)|"
     r"read-only file system",
     gettext_noop(
         "SciTeX Hub has no permission to change a file or folder of this "
         "project. Change its permissions, then try again.")),
    (r"pathspec .* did not match|is outside repository|there is no such path",
     gettext_noop("Git does not know this file. Reload the page and look again.")),
    (r"unknown revision|bad revision|bad object|invalid reference|"
     r"not a valid (ref|object)|not a commit",
     gettext_noop("This branch or commit does not exist in this project.")),
    (r"not a git repository", gettext_noop("This project has no Git repository yet.")),
)  # fmt: skip
_COMPILED = tuple((re.compile(p, re.I | re.M), words) for p, words in _CASES)
_SECRET_IN_URL = re.compile(r"(\w+://)[^/@\s]+@")


def git_words(text: str, project=None) -> str:
    """The sentence for what git wrote (its errors, and for a commit its output)."""
    for pattern, words in _COMPILED:
        if pattern.search(text):
            if words is _KEY and project is not None:
                return f"{_(words)} {answer_hint(project)}"
            return _(words)
    if "timed out" in text:
        return str(TOOK_TOO_LONG)
    return _(
        "Git could not do this. Please try again, and tell us if it happens again."
    )


def git_failed(text: str, project=None, *, what: str) -> str:
    """:func:`git_words`, with git's text written to the log. *what* names the step."""
    logger.warning(
        "git %s failed in project %s: %s",
        what,
        getattr(project, "pk", None),
        _SECRET_IN_URL.sub(r"\1", text.strip())[:2000],
    )
    return git_words(text, project)


__all__ = ["GIT_IN_ENGLISH", "git_failed", "git_words"]


# EOF
