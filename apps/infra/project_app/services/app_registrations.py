"""The ``scitex.apis`` registrations of the trusted packages, or an error.

``importlib.metadata`` answers with an empty list when a folder on the search
path cannot be read at that moment, and keeps that answer as long as the folder
does not change. For mounting an API that is a missing page. For the places
that hold confidential material (:func:`.grades.app_places`) "none" and "could
not look" must not be the same answer.

So this module reads the folders itself and lets every failure be one. And a
package the operator trusts by name (``SCITEX_HUB_API_TRUSTED_DISTRIBUTIONS``)
has to be there: a process that started before it was installed does not know
its places. An app counts whether or not any of its operations is enabled.
"""

from __future__ import annotations

import configparser
import fnmatch
import os
import re
import sys
from importlib import import_module, invalidate_caches
from pathlib import Path

GROUP = "scitex.apis"


class RegistrationsUnknown(RuntimeError):
    """It could not be found out what the installed apps register."""


def trusted_plugins() -> list:
    """The plugin object of every trusted package that registers one."""
    from django.conf import settings

    # Python, too, remembers a folder it could not read as an empty one.
    invalidate_caches()
    patterns = settings.SCITEX_API_TRUSTED_DISTRIBUTIONS
    trusted = {
        name: ref
        for name, ref in _installed().items()
        if any(fnmatch.fnmatch(ref[1], pattern) for pattern in patterns)
    }
    there = {_normal(distribution) for _target, distribution in trusted.values()}
    missing = [
        name
        for name in settings.SCITEX_HUB_API_NAMED_DISTRIBUTIONS
        if not any(sign in name for sign in "*?[") and _normal(name) not in there
    ]
    if missing:
        raise RegistrationsUnknown(f"trusted by name, but not found: {', '.join(missing)}")
    return [_load(name, target) for name, (target, _dist) in sorted(trusted.items())]


def _load(name: str, target: str):
    module, _, attribute = target.partition(":")
    try:
        return getattr(import_module(module), attribute)
    except Exception as exc:  # noqa: BLE001 - an app's import may raise anything
        raise RegistrationsUnknown(f"{name} ({target}) does not load") from exc


def _installed() -> dict[str, tuple[str, str]]:
    """``{registration: (target, distribution)}``, the first on the search path."""
    from scitex_sdk.app.api_plugin import discover_api_plugins

    found: dict[str, tuple[str, str]] = {}
    for root in dict.fromkeys(entry or "." for entry in sys.path):
        for name in _names(root):
            if name.endswith((".dist-info", ".egg-info")):
                for registration, target, distribution in _registrations(Path(root, name)):
                    found.setdefault(registration, (target, distribution))
    # What another finder than the folders of the search path knows.
    try:
        others = discover_api_plugins()
    except Exception as exc:  # noqa: BLE001 - two packages with one name, among others
        raise RegistrationsUnknown("the installed apps cannot be listed") from exc
    for ref in others:
        found.setdefault(ref.name, (ref.target, ref.distribution))
    return found


def _names(root: str) -> list[str]:
    try:
        return os.listdir(root)
    except (FileNotFoundError, NotADirectoryError):  # a path that is not there, a zip
        return []
    except OSError as exc:
        raise RegistrationsUnknown(f"{root} cannot be read") from exc


def _registrations(info: Path) -> list[tuple[str, str, str]]:
    text = _text(info / "entry_points.txt")
    if GROUP not in text:
        return []
    parser = configparser.ConfigParser(delimiters=("=",), interpolation=None)
    parser.optionxform = str  # type: ignore[assignment]
    try:
        parser.read_string(text)
    except configparser.Error as exc:
        raise RegistrationsUnknown(f"{info} cannot be understood") from exc
    if not parser.has_section(GROUP):
        return []
    named = re.search(
        r"^Name:\s*(\S+)", _text(info / "METADATA") or _text(info / "PKG-INFO"), re.MULTILINE
    )
    if named is None:
        raise RegistrationsUnknown(f"{info} has no name (is it being installed?)")
    return [(key, value.strip(), named[1]) for key, value in parser.items(GROUP)]


def _text(file: Path) -> str:
    try:
        return file.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError):
        return ""
    except (OSError, UnicodeDecodeError) as exc:
        raise RegistrationsUnknown(f"{file} cannot be read") from exc


def _normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


# EOF
