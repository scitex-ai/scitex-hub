"""``collectstatic``, skipped when its last output still stands.

Production ran ``collectstatic`` at every container start. On 2026-12-22 it
copied 0 of 4,586 files and still hashed and compressed 17,960 again: about 2.5
of the 5 minutes the site was away for a restart.

The last run is kept only when nothing it depends on has changed (every source
file's name, size and time; the storage backend and its code; the versions of
Django and WhiteNoise) and everything it made is still there (each file the
manifest names, and the manifest itself). Anything else, a missing or
unreadable record included, runs the full ``collectstatic``.
"""

from __future__ import annotations

import hashlib
import inspect
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from django.conf import settings
from django.contrib.staticfiles.finders import get_finders
from django.core.checks import Tags
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils.module_loading import import_string

RECORD = ".collected.json"
MANIFEST = "staticfiles.json"


def _version(package: str) -> str:
    try:
        return version(package)
    except PackageNotFoundError:
        return ""


def sources_digest() -> str:
    """What the output depends on, as one digest."""
    digest = hashlib.sha256()
    backend = settings.STORAGES["staticfiles"]
    storage = import_string(backend["BACKEND"])
    digest.update(json.dumps(backend, sort_keys=True, default=str).encode())
    digest.update(Path(inspect.getfile(storage)).read_bytes())
    for package in ("django", "whitenoise"):
        digest.update(f"{package} {_version(package)}\n".encode())
    for finder in get_finders():
        # In the finders' own order: the first file of a name wins.
        for name, where in finder.list(["CVS", ".*", "*~"]):
            prefix = getattr(where, "prefix", None) or ""
            stat = Path(where.path(name)).stat()
            digest.update(
                f"{prefix}/{name}\0{stat.st_size}\0{stat.st_mtime_ns}\n".encode()
            )
    return digest.hexdigest()


def output_digest(root: Path) -> str | None:
    """The manifest's digest, when every file it names is there; else None."""
    try:
        raw = (root / MANIFEST).read_bytes()
        made = json.loads(raw)["paths"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not made or not all((root / name).is_file() for name in made.values()):
        return None
    return hashlib.sha256(raw).hexdigest()


def still_stands(root: Path, sources: str) -> bool:
    output = output_digest(root)
    if output is None:
        return False
    try:
        said = json.loads((root / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return said == {"sources": sources, "output": output}


class Command(BaseCommand):
    help = "Run collectstatic unless its last output still stands."
    requires_system_checks = [Tags.staticfiles]  # as collectstatic itself

    def handle(self, *args, **options):
        root = Path(settings.STATIC_ROOT)
        sources = sources_digest()
        if still_stands(root, sources):
            self.stdout.write("Static files unchanged since the last run: kept.")
            return
        # A run that stops half way must not leave the old record behind.
        (root / RECORD).unlink(missing_ok=True)
        call_command("collectstatic", interactive=False, verbosity=options["verbosity"])
        output = output_digest(root)
        if output is not None:
            (root / RECORD).write_text(
                json.dumps({"sources": sources, "output": output}), encoding="utf-8"
            )
