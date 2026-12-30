"""A project's files as one streamed zip (``hub.projects.export``, Download ZIP).

The one archive builder behind both doors out of the Hub:

* the API's signed ``GET /signed/exports/<token>`` (``hub_api._export``);
* the project page's session "Download ZIP" (``views.projects.archive``).

What goes in is what the file listing shows (``file_tree_builder.is_listed_name``
on every path component, so VCS metadata, hidden dot-entries and tool
directories stay out), read through the repository barrier: a symlink whose
target leaves the project, or lands on an unlisted path, is skipped, and a
symlinked directory is not followed (no loops, no second copy).

The zip is written to a non-seekable sink and drained after every chunk, so
memory stays at one chunk plus zip headers whatever the project's size; the
caller wraps :func:`stream` in a ``StreamingHttpResponse``.

A file the virus scan found something in is left out for everyone but the
project's members (:func:`for_user`); a short list in the zip names what is
missing and why.

Size: :func:`limit_bytes` is the smaller of :data:`MAX_EXPORT_BYTES` and the
caller's storage quota (``spend_app.services.gate.effective_quotas``), checked
on the uncompressed total before any byte is sent. Somebody without an account
has no quota: ``STORAGE_QUOTAS["public_archive_gb"]`` is the limit.

A file that goes away or cannot be read while the zip is on its way does not
break the zip; the list in it names that file, too.
"""

from __future__ import annotations

import os
import zipfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

from django.http import StreamingHttpResponse
from django.utils.http import content_disposition_header

from apps.infra.project_app.services.file_findings import kept_from
from apps.infra.project_app.services.file_tree_builder import is_listed_name
from apps.infra.project_app.services.filesystem.paths import get_project_root_path
from apps.infra.project_app.services.filesystem.permissions import (
    is_hidden_repository_path,
    resolve_repository_path,
)
from apps.infra.project_app.services.hidden_files import hides_from
from apps.user_content import harden_user_file_headers

#: Hard ceiling of one export (uncompressed), before the caller's own quota.
MAX_EXPORT_BYTES = 5 * 1024**3
_CHUNK = 1024 * 1024
#: The entry that names the files left out, when there are any.
LEFT_OUT = "FILES-LEFT-OUT.txt"


def project_root(project) -> Path | None:
    """The local directory of ``project``, or ``None`` (remote, or none yet).

    A remote project's files live on the user's machine, not on the Hub, so
    there is nothing to archive here.
    """
    if getattr(project, "project_type", "local") == "remote":
        return None
    root = get_project_root_path(project.owner, project)
    return root.resolve() if root is not None and root.is_dir() else None


def _listed(relative: PurePosixPath) -> bool:
    return all(is_listed_name(part) for part in relative.parts)


def members(root: Path) -> list[tuple[Path, str]]:
    """``(file, arcname)`` for every exported file under ``root``, sorted."""
    found = []
    for base, dirs, names in os.walk(root):
        here = Path(base)
        dirs[:] = sorted(
            d for d in dirs if is_listed_name(d) and not (here / d).is_symlink()
        )
        for name in names:
            if not is_listed_name(name):
                continue
            arcname = (here / name).relative_to(root).as_posix()
            target = resolve_repository_path(root, arcname)
            if target is None or not target.is_file():
                continue
            if not _listed(PurePosixPath(target.relative_to(root).as_posix())):
                continue
            found.append((target, arcname))
    return sorted(found, key=lambda item: item[1])


def for_user(project, files: list[tuple[Path, str]], user):
    """``(files, left_out)``: what *user* gets, and the names of the rest.

    Hidden files are not in the ZIP of somebody who is no member, nor in the list.
    """
    if hides_from(user, project):
        files = [item for item in files if not is_hidden_repository_path(item[1])]
    kept = {finding.target for finding in kept_from(user, project)}
    given = [item for item in files if str(item[0]) not in kept]
    return given, [name for path, name in files if str(path) in kept]


def total_bytes(files: list[tuple[Path, str]]) -> int:
    """The uncompressed size of ``files``."""
    total = 0
    for path, _arcname in files:
        try:
            total += path.stat().st_size
        except OSError:
            continue  # gone meanwhile; stream() names it
    return total


def limit_bytes(user) -> int:
    """The largest export ``user`` may take: the cap, or their storage quota."""
    from apps.infra.spend_app.services import gate
    from config.settings.quotas import STORAGE_QUOTAS

    if gate.has_account(user):
        quota_gb = int(gate.effective_quotas(user)["storage"]["total_gb"])
    else:
        quota_gb = int(STORAGE_QUOTAS["public_archive_gb"])
    return min(MAX_EXPORT_BYTES, quota_gb * 1024**3)


class _Sink:
    """A write-only, non-seekable buffer that ``zipfile`` streams into."""

    def __init__(self):
        self._buffer = bytearray()

    def write(self, data) -> int:
        self._buffer.extend(data)
        return len(data)

    def flush(self) -> None:
        return None

    def drain(self) -> bytes:
        data = bytes(self._buffer)
        self._buffer.clear()
        return data


def stream(files: list[tuple[Path, str]], left_out: list[str] = ()) -> Iterator[bytes]:
    """The zip of ``files``, chunk by chunk; ``left_out`` names what is missing."""
    sink = _Sink()
    unread = []
    with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, arcname in files:
            try:
                info = zipfile.ZipInfo.from_file(path, arcname)
                src = open(path, "rb")
            except OSError:
                unread.append(arcname)
                continue
            info.compress_type = zipfile.ZIP_DEFLATED
            large = info.file_size >= zipfile.ZIP64_LIMIT
            with src, archive.open(info, "w", force_zip64=large) as dest:
                while chunk := src.read(_CHUNK):
                    dest.write(chunk)
                    if data := sink.drain():
                        yield data
            if data := sink.drain():
                yield data
        notes = [
            f"{why}\n\n" + "".join(f"{name}\n" for name in names)
            for why, names in (
                (
                    "A virus scan found something in these files, so only the "
                    "members of the project get them:",
                    left_out,
                ),
                ("These files could not be read:", unread),
            )
            if names
        ]
        if notes:
            archive.writestr(LEFT_OUT, "\n".join(notes))
    yield sink.drain()


def response(
    project, files: list[tuple[Path, str]], left_out: list[str] = ()
) -> StreamingHttpResponse:
    """A download of ``files`` named ``<slug>.zip``."""
    reply = StreamingHttpResponse(
        stream(files, left_out), content_type="application/zip"
    )
    reply.headers["Content-Disposition"] = content_disposition_header(
        True, f"{project.slug}.zip"
    )
    return harden_user_file_headers(reply)


__all__ = [
    "LEFT_OUT",
    "MAX_EXPORT_BYTES",
    "for_user",
    "limit_bytes",
    "members",
    "project_root",
    "response",
    "stream",
    "total_bytes",
]
