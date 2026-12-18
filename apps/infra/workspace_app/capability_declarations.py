#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check the ``actions`` apps declare in their manifests (run by a test)."""

from __future__ import annotations

import re

from .capabilities import MAX_DESCRIPTION, MAX_TITLE, operation_index
from .registry import get_all_modules

_ID = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")


def declaration_problems() -> list:
    """What is wrong with the declared actions; empty when all is well."""
    index = operation_index()
    problems = []
    known = {
        f"{m.name}.{d.get('id')}" for m in get_all_modules() for d in m.actions
    }
    for module in get_all_modules():
        seen = set()
        for declared in module.actions:
            where = f"{module.name}: {declared.get('id')!r}"
            cap_id = declared.get("id", "")
            if not isinstance(cap_id, str) or not _ID.match(cap_id):
                problems.append(f"{where}: id must be lowercase kebab-case")
            if cap_id in seen:
                problems.append(f"{where}: id declared twice")
            seen.add(cap_id)
            for key, limit in (("title", MAX_TITLE), ("description", MAX_DESCRIPTION)):
                text = declared.get(key, "")
                if not text or len(text) > limit:
                    problems.append(f"{where}: {key} must be 1..{limit} characters")
            unknown = set(declared) - {
                "id",
                "title",
                "description",
                "operation",
                "next",
            }
            if unknown:
                problems.append(f"{where}: unknown keys {sorted(unknown)}")
            for following in declared.get("next", []):
                if following not in known:
                    problems.append(f"{where}: next {following!r} is not declared")
            operation = declared.get("operation")
            if operation and operation not in index:
                problems.append(f"{where}: operation {operation!r} is not served")
    return problems


# EOF
