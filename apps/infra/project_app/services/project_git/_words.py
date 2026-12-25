"""What went wrong with a project's repository, for the code and for the person."""

from __future__ import annotations

#: git's own words for a folder without a repository. Callers know them already.
NO_REPOSITORY = "fatal: not a git repository"
NO_ORIGIN = "fatal: 'origin' does not appear to be a git repository"
#: The start of what a refused call writes; ``services.git_words`` knows it.
REFUSED = "fatal: the Hub does not open this repository"
ELSEWHERE = "fatal: the Hub does not send to this address"
NO_ACCOUNT = "fatal: the Hub has no recorded Git account of the owner"


def one_line(value, longest: int = 500) -> str:
    """*value* as one line of plain signs, for the log."""
    shown = "".join(c if c.isprintable() or c == "\n" else "?" for c in str(value))
    return shown[:longest].replace("\r\n", " ").replace("\n", " ")


class RepositoryRefused(Exception):
    """The Hub does not run Git here. ``kind`` is for the code, the rest for the log."""

    def __init__(self, kind: str, detail: str):
        super().__init__(detail)
        self.kind = kind
        self.detail = detail

    def stderr(self) -> str:
        if self.kind == "none":
            return NO_REPOSITORY
        if self.kind == "origin":
            return NO_ORIGIN
        first = {"address": ELSEWHERE, "account": NO_ACCOUNT}.get(self.kind, REFUSED)
        return f"{first}: {self.detail}"


# EOF
