"""Every tool page's scripts load in production, and the QR library is ours.

Two tools shipped broken without any test noticing:

* The password page's Vite entry was classed as a dev-installed app, so
  production rendered ``console.error("[vite] missing entry: ...")`` instead of
  the script and the page never generated anything.
* The QR page loaded ``qrcode@1.5.3/build/qrcode.min.js`` from a CDN, a path
  that does not exist (404), so no code was ever drawn.

The first test renders every tool page as production does (DEBUG off) against
a manifest that knows exactly the Vite sources present in the repo, i.e. what
the build would emit, and fails on any "missing entry". It catches both a
wrong dev-app classification and an entry whose source file is gone.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from apps.infra.public_app.templatetags import vite
from apps.workspace.tools_app.urls import urlpatterns

ROOT = Path(__file__).resolve().parents[4]
QR_TEMPLATE = (
    ROOT / "apps/workspace/tools_app/templates/tools_app/tools/generate-qr.html"
)
QR_VENDOR = ROOT / "static/vendor/qrcode/qrcode-1.4.4.min.js"

#: /apps/tools/run-stats/ forwards signed-in users to the Stats app.
TOOL_NAMES = sorted(
    p.name
    for p in urlpatterns
    if (p.name or "").startswith("tool_") and p.name != "tool_run_stats"
)


def _vite_sources():
    """Repo-relative paths of every TypeScript source a Vite entry can name."""
    found = list((ROOT / "static").glob("**/ts/**/*.ts"))
    found += list((ROOT / "apps").glob("**/static/**/ts/**/*.ts"))
    return sorted(str(p.relative_to(ROOT)) for p in found)


def _built_name(source):
    return source.replace("/", "_") + ".js"


@pytest.fixture
def production_scripts(settings, tmp_path):
    """Serve pages as production does, from a real manifest file on disk.

    The manifest has one entry per TypeScript source in the repo, which is
    what the build emits. ``apps`` points at the real tree because the tag
    finds an app's folder (workspace/ or infra/) under BASE_DIR.

    The tag caches that folder per app for the whole process. Another test
    that pointed BASE_DIR elsewhere can leave "public_app -> apps/" behind
    (seen in CI under xdist), so the cache is emptied before and after.
    """
    (tmp_path / "apps").symlink_to(ROOT / "apps")
    manifest = tmp_path / "staticfiles" / "vite" / ".vite" / "manifest.json"
    manifest.parent.mkdir(parents=True)
    entries = {s: {"file": _built_name(s), "isEntry": True} for s in _vite_sources()}
    manifest.write_text(json.dumps(entries), encoding="utf-8")
    settings.BASE_DIR = tmp_path
    settings.DEBUG = False
    settings.VITE_USE_BUILD = True
    vite._app_group_cache.clear()
    yield entries
    vite._app_group_cache.clear()


@pytest.fixture
def signed_in(django_user_model):
    user = django_user_model.objects.create_user(
        username="tool-scripts", email="tool-scripts@example.com", password="x-Unused-1"
    )
    client = Client()
    client.force_login(user)
    return client


def test_there_are_tool_pages_to_check():
    # Arrange
    expected_at_least = 25
    # Act
    count = len(TOOL_NAMES)
    # Assert
    assert count >= expected_at_least


@pytest.mark.django_db
@pytest.mark.parametrize("name", TOOL_NAMES)
def test_no_tool_page_renders_a_missing_vite_entry(production_scripts, signed_in, name):
    # Arrange
    url = reverse(f"tools_app:{name}")
    # Act
    response = signed_in.get(url)
    html = response.content.decode()
    # Assert
    assert (response.status_code, "missing entry" in html) == (200, False)


@pytest.mark.django_db
def test_the_password_page_gets_its_built_script(production_scripts, signed_in):
    # Arrange
    url = reverse("tools_app:tool_generate_password")
    # Act
    html = signed_in.get(url).content.decode()
    # Assert
    assert (
        _built_name(
            "apps/workspace/tools_app/static/tools_app/ts/password-generator.ts"
        )
        in html
    )


def test_the_qr_page_loads_the_vendored_library_not_a_cdn():
    # Arrange
    text = QR_TEMPLATE.read_text(encoding="utf-8")
    # Act
    found = (
        "vendor/qrcode/qrcode-1.4.4.min.js" in text,
        "cdn.jsdelivr.net/npm/qrcode" in text,
        QR_VENDOR.is_file(),
    )
    # Assert
    assert found == (True, False, True)


def test_the_vendored_qr_library_is_the_browser_build():
    # Arrange
    head = QR_VENDOR.read_text(encoding="utf-8")[:400]
    # Act
    exposes_global = "r.QRCode=t()" in head
    # Assert
    assert exposes_global
