"""Open a project file in a web form and save it without losing anything.

A form can only return text. A file that is not UTF-8 (Japanese public data is
often cp932) therefore must not be opened there: leaving out what cannot be
read would delete it on saving. Browsers also send every line end as CRLF, so
the file's own line ends are put back.
"""

from pathlib import Path


class NotEditable(ValueError):
    """The file is not UTF-8 text; editing it as text would damage it."""


def read_editable(path: Path) -> str:
    """The file's exact text, line ends included."""
    try:
        return Path(path).read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise NotEditable(
            f"'{Path(path).name}' is not UTF-8 text, so it cannot be edited here. "
            "The file was not changed."
        ) from exc


def save_edited(path: Path, submitted: str) -> None:
    """Write a form's text over the file, with the line ends the file had."""
    from .keys_in_changes import check_save

    current = read_editable(path)
    text = submitted.replace("\r\n", "\n")
    if current.count("\r\n") * 2 > current.count("\n"):
        text = text.replace("\n", "\r\n")
    check_save(path, text)
    Path(path).write_bytes(text.encode("utf-8"))


# EOF
