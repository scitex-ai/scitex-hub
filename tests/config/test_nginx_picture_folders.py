#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The picture folders hand out pictures, with the policy of every user file.

The front serves them from disk, so the rule stands in its configuration, in
each of the two files. One assertion per test (STX-TQ007).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from apps.user_content import SANDBOX_CSP

NGINX = Path(__file__).resolve().parents[2] / "deployment/docker/common/nginx"
FOLDERS = [
    (name, folder)
    for name in ("nginx.conf", "nginx_prod.conf")
    for folder in ("avatars", "organization_avatars")
]
every_folder = pytest.mark.parametrize("name, folder", FOLDERS)


def _block(name: str, folder: str) -> str:
    text = (NGINX / name).read_text()
    return text.split(f"location ^~ /media/{folder}/ {{", 1)[1].split("\n        }", 1)[0]


def _handed_out(name: str, folder: str, file: str) -> bool:
    """Whether the rule of the block lets *file* through."""
    rule = re.search(r'if \(\$uri !~\* "(.+?)"\) \{ return 403; \}', _block(name, folder))
    return bool(re.search(rule.group(1), f"/media/{folder}/{file}", re.IGNORECASE))


@every_folder
@pytest.mark.parametrize("file", ["a.png", "a.jpg", "A.JPEG", "a.webp", "a.gif"])
def test_a_picture_is_handed_out(name, folder, file):
    # Arrange
    wanted = file
    # Act
    answer = _handed_out(name, folder, wanted)
    # Assert
    assert answer


@every_folder
@pytest.mark.parametrize("file", ["a.html", "a.svg", "a.xml", "a.js", "a.pdf", "a", "a.png.html"])
def test_nothing_else_is(name, folder, file):
    # Arrange
    wanted = file
    # Act
    answer = _handed_out(name, folder, wanted)
    # Assert
    assert not answer


@every_folder
def test_the_policy_is_the_one_of_every_user_file(name, folder):
    # Arrange
    line = f'add_header Content-Security-Policy "{SANDBOX_CSP}" always;'
    # Act
    block = _block(name, folder)
    # Assert
    assert line in block


@every_folder
def test_the_type_is_not_guessed(name, folder):
    # Arrange
    line = 'add_header X-Content-Type-Options "nosniff" always;'
    # Act
    block = _block(name, folder)
    # Assert
    assert line in block


# EOF
