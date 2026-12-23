"""What the virus scan of project files remembers.

Few rows: one :class:`FileFinding` per file something was found in, and one
:class:`FileScan` per project for how far its scan has come. Written by
``services.file_scan``, read by ``services.file_findings``.

The links to the project have no database constraint: a release that does not
know these tables (after a rollback) must still be able to delete a project.
"""

from __future__ import annotations

import os

from django.db import models
from django.db.models.functions import Now
from django.utils import timezone


def printable(path: bytes) -> str:
    """A path to show or to store as text; a file name may hold any byte."""
    text = path.decode("utf-8", "replace")
    return "".join(c if c.isprintable() else "\N{REPLACEMENT CHARACTER}" for c in text)


class FileFinding(models.Model):
    """The scan found something in this file. Kept until a scan finds the file
    clean, or the file is gone."""

    project = models.ForeignKey(
        "project_app.Project",
        on_delete=models.CASCADE,
        related_name="file_findings",
        db_constraint=False,
    )
    #: Relative to the project: the exact bytes of the name on disk.
    path_bytes = models.BinaryField(db_default=b"")
    #: What ClamAV calls it.
    name = models.CharField(max_length=255, db_default="")
    found_at = models.DateTimeField(default=timezone.now, db_default=Now())
    #: The mail to the owner: when it went out, and when it was last tried.
    told_at = models.DateTimeField(null=True, blank=True)
    mail_tried_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self) -> str:
        return f"project {self.project_id}: {self.shown_path} ({self.name})"

    @property
    def path(self) -> str:
        """The relative path, as the ``os`` functions take it."""
        return os.fsdecode(bytes(self.path_bytes))

    @property
    def shown_path(self) -> str:
        return printable(bytes(self.path_bytes))


class FileScan(models.Model):
    """How far the scan of one project has come."""

    project = models.OneToOneField(
        "project_app.Project",
        on_delete=models.CASCADE,
        related_name="file_scan",
        primary_key=True,
        db_constraint=False,
    )
    #: Its last turn (the project that waited longest is next), and the last
    #: turn that reached the end of the project.
    checked_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    #: 8 bytes for each file already scanned as it is now (``file_scan._key``).
    seen = models.BinaryField(default=bytes, db_default=b"")
    #: Files scanned before this are not in ``seen``: when the project was
    #: first looked at, or its turn to be scanned again came.
    since = models.DateTimeField(default=timezone.now, db_default=Now())
    #: Files that could not be scanned: ``{path: {"why", "key", "at", "large"}}``.
    not_scanned = models.JSONField(default=dict, db_default={}, blank=True)

    def __str__(self) -> str:
        return f"scan of project {self.project_id}"


# EOF
