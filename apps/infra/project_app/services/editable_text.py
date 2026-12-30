"""Open a project file in a web form and save it without losing anything.

A form can only return text. A file that is not UTF-8 (Japanese public data is
often cp932) therefore must not be opened there: leaving out what cannot be
read would delete it on saving. Browsers also send every line end as CRLF, so
the file's own line ends are put back.
"""

from pathlib import Path

BOM = "\ufeff"


class NotEditable(ValueError):
    """The file is not UTF-8 text; editing it as text would damage it."""


class ChangedMeanwhile(ValueError):
    """The file is no longer the one that was opened."""


def _compared(text: str) -> str:
    """*text* without what a browser changes in it: line ends, and the BOM."""
    return text.removeprefix(BOM).replace("\r\n", "\n")


def read_editable(path: Path) -> str:
    """The file's exact text, line ends included."""
    try:
        return Path(path).read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise NotEditable(
            f"'{Path(path).name}' is not UTF-8 text, so it cannot be edited here. "
            "The file was not changed."
        ) from exc


def save_edited(path: Path, submitted: str, opened: str | None = None) -> None:
    """Write a form's text over the file, with the line ends the file had.

    ``opened`` is the text the person started from: when the file has another
    one by now, :class:`ChangedMeanwhile` is raised and nothing is written.
    """
    from .keys_in_changes import check_save

    current = read_editable(path)
    if opened is not None and _compared(opened) != _compared(current):
        raise ChangedMeanwhile(Path(path).name)
    text = submitted.replace("\r\n", "\n")
    if current.startswith(BOM) and not text.startswith(BOM):
        text = BOM + text
    if current.count("\r\n") * 2 > current.count("\n"):
        text = text.replace("\n", "\r\n")
    check_save(path, text)
    Path(path).write_bytes(text.encode("utf-8"))


# EOF
