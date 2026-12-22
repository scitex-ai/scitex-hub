"""Every Hub address the console's scripts call is one the Hub serves."""

import re
from pathlib import Path

import pytest
from django.urls import Resolver404, resolve

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = [
    ROOT / "apps/workspace/console_app/static/console_app/ts",
    ROOT / "apps/workspace/writer_app/static/writer_app/ts/_writer",
]
_CALL = re.compile(r"[`\"'](/(?:code|apps/console|api/workspace)/[\w./${}()-]*)")


def _addresses():
    found = set()
    for folder in SCRIPTS:
        for script in folder.rglob("*.ts"):
            for address in _CALL.findall(script.read_text(encoding="utf-8")):
                # `${filePath}` and the like stand for one value.
                found.add(re.sub(r"\$\{.*\}", "1", address))
    return sorted(a for a in found if "/api/" in a)


def test_the_scripts_call_the_api_at_all():
    # Arrange
    expected = "/apps/console/api/save/"
    # Act
    addresses = _addresses()
    # Assert
    assert expected in addresses


@pytest.mark.parametrize("address", _addresses())
def test_the_address_is_served_by_the_hub(address):
    # Arrange: a project page would take any /<owner>/<name>/ address.
    try:
        # Act
        served_by = resolve(address).func.__module__
    except Resolver404:
        served_by = "nobody"
    # Assert
    assert served_by != "nobody" and "project_app" not in served_by
