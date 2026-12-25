"""Owner-filtered browser projection of Dev's public installed skill readers.

The readers look through the installed packages and parse every skill's head,
which takes a tenth of a second or more of computing. A search robot that asks
for a page each second kept the whole server busy with it. The packages change
with the image, so an answer is kept in this process for ``KEPT_SECONDS``. Only
good answers are kept: what is missing or invalid is looked up again.
"""

import re
import time
from hashlib import sha256
from importlib import metadata
from pathlib import Path

from scitex_sdk.app.api_catalog import skill_docs_path

from .interface_catalog import _distribution_name
from .skill_summary import skill_description_summary


#: How long an answer is kept. Development servers see an edited skill after it.
KEPT_SECONDS = 600.0
#: More answers than there are skills today (about 1,300); then all are dropped.
KEPT_ANSWERS = 3000
_kept: dict = {}


def _keep(what, owner, make, good=lambda answer: True):
    """*make*'s answer, or the one kept for *what* of this installation of *owner*."""
    try:
        place = str(metadata.distribution(owner).locate_file(""))
    except metadata.PackageNotFoundError:
        return make()
    key = (owner, place, *what)
    until, answer = _kept.get(key, (0.0, None))
    if time.monotonic() < until:
        return answer
    answer = make()
    if good(answer):
        if len(_kept) >= KEPT_ANSWERS:
            _kept.clear()
        _kept[key] = (time.monotonic() + KEPT_SECONDS, answer)
    return answer


def is_public_package(owner: str) -> bool:
    """Whether the skills of *owner* may be shown to anybody.

    A package is public when the public registry of scitex-dev names it, or the
    setting ``PUBLIC_SKILL_PACKAGES`` does. Any other package, such as an app
    made for one customer, is refused: a new one stays unseen until it is named.
    """
    import scitex_dev
    from django.conf import settings

    named = {row["pypi_name"] for row in scitex_dev.ECOSYSTEM.values()}
    return owner in named or owner in settings.PUBLIC_SKILL_PACKAGES


def installed_skill_guides(package):
    """List public identifiers and descriptions, never resource filesystem paths."""
    owner = _distribution_name(package)
    if not is_public_package(owner):
        return {"state": "unavailable", "entries": []}
    return _keep(
        ("guides",),
        owner,
        lambda: _list_guides(owner),
        lambda answer: answer["state"] == "available",
    )


def _hidden(namespace, name, text):
    """Whether a text stays unseen: it is listed, or it shows the inside of our house."""
    from django.conf import settings

    return f"{namespace}/{name}" in settings.HIDDEN_SKILL_PAGES or any(
        re.search(mark, text) for mark in settings.HIDDEN_SKILL_MARKS
    )


def is_hidden_file(namespace, name, body: bytes) -> bool:
    return _hidden(namespace, name, body.decode("utf-8", errors="replace"))


def _read_all(owner):
    """``{(namespace, name): (row, text)}`` of the texts of *owner* that are shown.

    ``list_skills`` refuses a text outside the package's own folder, so the file
    it names is the one to read. ``get_skill`` finds only skills that are
    registered under a name of their own, not those a package ships beside them.
    """
    from scitex_dev.ecosystem import list_skills

    texts = {}
    for namespace, rows in list_skills(package=owner).items():
        for row in rows:
            identity = (namespace, row["name"])
            if _distribution_name(row.get("owner", "")) != owner or identity in texts:
                raise ValueError("the skills of this package have no single owner")
            texts[identity] = (row, Path(row["path"]).read_text(encoding="utf-8"))
    return {
        identity: found
        for identity, found in texts.items()
        if not _hidden(*identity, found[1])
    }


def _list_guides(owner):
    try:
        from scitex_dev.skill_registry import INSTALL_CAPABILITIES, SkillRegistryError
    except ImportError:
        return {"state": "unavailable", "entries": []}
    if "owned-skill-read-v1" not in INSTALL_CAPABILITIES:
        return {"state": "unavailable", "entries": []}
    try:
        texts = _keep(("texts",), owner, lambda: _read_all(owner))
        entries = [
            {
                "owner": owner,
                "namespace": namespace,
                "name": name,
                "description": row.get("description", ""),
                "summary": skill_description_summary(row.get("description", "")),
                "version": row.get("version", "unknown"),
                # A folder in the name stays a folder: an address with an
                # escaped slash is refused on its way here.
                "url": skill_docs_path(owner, namespace, name).replace("%2F", "/"),
            }
            for (namespace, name), (row, _) in texts.items()
        ]
    except (SkillRegistryError, OSError, ValueError, KeyError, TypeError):
        return {"state": "invalid", "entries": []}
    return {"state": "available", "entries": entries}


def read_installed_skill(package, namespace, name):
    """Admit an exact listed owner/namespace/name before the contained Dev read."""
    owner = _distribution_name(package)
    listing = installed_skill_guides(owner)
    if listing["state"] != "available":
        raise LookupError("Installed skill discovery is unavailable or invalid")
    matches = [
        row
        for row in listing["entries"]
        if row["namespace"] == namespace and row["name"] == name
    ]
    if len(matches) != 1:
        raise LookupError("No unique installed skill for this owner")
    return _keep(
        ("skill", namespace, name),
        owner,
        lambda: _read_skill(owner, namespace, name, matches[0]),
    )


def _read_skill(owner, namespace, name, listed):
    try:
        texts = _keep(("texts",), owner, lambda: _read_all(owner))
        content = texts[namespace, name][1]
    except (LookupError, OSError, ValueError) as exc:
        raise LookupError("Installed skill resource unavailable") from exc
    return {
        **listed,
        "content": content,
        "sha256": sha256(content.encode()).hexdigest(),
    }
