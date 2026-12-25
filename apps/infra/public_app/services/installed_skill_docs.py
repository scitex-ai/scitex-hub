"""Owner-filtered browser projection of Dev's public installed skill readers.

The readers look through the installed packages and parse every skill's head,
which takes a tenth of a second or more of computing. A search robot that asks
for a page each second kept the whole server busy with it. The packages change
with the image, so an answer is kept in this process for ``KEPT_SECONDS``. Only
good answers are kept: what is missing or invalid is looked up again.
"""

import time
from hashlib import sha256
from importlib import metadata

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


def installed_skill_guides(package):
    """List public identifiers and descriptions, never resource filesystem paths."""
    owner = _distribution_name(package)
    return _keep(
        ("guides",),
        owner,
        lambda: _list_guides(owner),
        lambda answer: answer["state"] == "available",
    )


def _list_guides(owner):
    try:
        from scitex_dev.ecosystem import list_skills
        from scitex_dev.skill_registry import INSTALL_CAPABILITIES, SkillRegistryError
    except ImportError:
        return {"state": "unavailable", "entries": []}
    if "owned-skill-read-v1" not in INSTALL_CAPABILITIES:
        return {"state": "unavailable", "entries": []}
    try:
        listed = list_skills(package=owner)
        entries = []
        identities = set()
        for namespace, rows in listed.items():
            for row in rows:
                if _distribution_name(row.get("owner", "")) != owner:
                    return {"state": "invalid", "entries": []}
                name = row["name"]
                identity = (namespace, name)
                if identity in identities:
                    return {"state": "invalid", "entries": []}
                identities.add(identity)
                entries.append(
                    {
                        "owner": owner,
                        "namespace": namespace,
                        "name": name,
                        "description": row.get("description", ""),
                        "summary": skill_description_summary(row.get("description", "")),
                        "version": row.get("version", "unknown"),
                        "url": skill_docs_path(owner, namespace, name),
                    }
                )
        return {"state": "available", "entries": entries}
    except (SkillRegistryError, OSError, ValueError, KeyError, TypeError):
        return {"state": "invalid", "entries": []}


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
    from scitex_dev.ecosystem import get_skill
    from scitex_dev.skill_registry import SkillRegistryError

    try:
        content = get_skill(namespace, name, owner=owner)
    except (SkillRegistryError, OSError, ValueError) as exc:
        raise LookupError("Installed skill resource unavailable") from exc
    if content is None:
        raise LookupError("Installed skill resource unavailable")
    return {
        **listed,
        "content": content,
        "sha256": sha256(content.encode()).hexdigest(),
    }
