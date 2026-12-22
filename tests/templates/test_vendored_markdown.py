"""The shared shell can render chat without fetching third-party scripts."""

import base64
import hashlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "templates/global_base_partials/global_body_scripts.html"
VENDOR = ROOT / "static/vendor/markdown"


@pytest.mark.parametrize(
    "filename",
    [
        "highlight-11.9.0.min.js",
        "highlightjs-line-numbers-2.8.0.min.js",
        "marked-11.1.1.min.js",
        "purify-3.5.0.min.js",
    ],
)
def test_markdown_script_is_local_and_matches_its_integrity_pin(filename):
    digest = hashlib.sha384((VENDOR / filename).read_bytes()).digest()
    integrity = "sha384-" + base64.b64encode(digest).decode()
    url = "{% static 'vendor/markdown/" + filename + "' %}"
    assert f'src="{url}" integrity="{integrity}"' in SCRIPTS.read_text()


def test_markdown_loads_offline_and_a_missing_local_script_is_reported(live_server):
    from tests.apps.onboarding_browser import local_signup_page

    # The PWA worker can serve a cached script without a browser network request.
    with local_signup_page(
        live_server, viewport={"width": 390, "height": 700}, service_workers="block"
    ) as page:
        page.goto(live_server.url + "/", wait_until="load")
        assert page.evaluate(
            """() => typeof hljs.lineNumbersBlock === "function"
                && DOMPurify.sanitize(marked.parse("**hello**")).includes("<strong>hello</strong>")"""
        )
        banner = page.locator("#stx-load-error-banner")
        assert banner.count() == 0

        blocked = []

        def block_script(route):
            blocked.append(route.request.url)
            route.abort()

        url = page.locator('script[src*="/vendor/markdown/highlight-"]').evaluate(
            "script => script.src"
        )
        page.route(url, block_script)
        page.reload(wait_until="load")
        assert url in blocked
        banner.wait_for(state="visible", timeout=5000)
