"""A refused clipboard says "Copy failed" on every tool, never "Copied".

The clipboard is made to refuse (as a browser does without permission) and
each tool's copy button is pressed. Buttons that only appear after a result
(repository, transcript, PDF text, LaTeX) are enabled and shown first: the
point is what the button says, not what it copies.
"""

import pytest

REFUSE = """
Object.defineProperty(Clipboard.prototype, "writeText", {
  configurable: true,
  value: () => Promise.reject(new DOMException("refused (test)", "NotAllowedError")),
});
"""

#: (tool path, copy button selector)
CASES = [
    ("format-json", "#copyBtn"),
    ("render-md", "#copyMdBtn"),
    ("render-md", "#copyHtmlBtn"),
    ("diff-texts", "#copyBtn"),
    ("pick-color", ".copy-btn[data-format='hex']"),
    ("concat-repo", "#copyBtn"),
    ("transcribe-audio", "#copyBtn"),
    ("extract-pdf", "#copyBtn"),
    ("convert-docx-to-latex", "#copyLatexBtn"),
]

PRESS = """(sel) => {
  const b = document.querySelector(sel);
  b.disabled = false;
  b.style.display = "";
  b.hidden = false;
  b.click();
}"""


@pytest.fixture
def refused_page(browser, pw_base_url):
    context = browser.new_context(base_url=pw_base_url)
    context.add_init_script(REFUSE)
    page = context.new_page()
    yield page
    context.close()


@pytest.mark.parametrize("tool,selector", CASES)
def test_a_refused_copy_says_copy_failed(refused_page, tool, selector):
    # Arrange
    refused_page.goto(f"/apps/tools/{tool}/", wait_until="load")
    refused_page.wait_for_function("() => typeof window.stxCopy === 'function'")
    # Act
    refused_page.evaluate(PRESS, selector)
    button = refused_page.locator(selector)
    refused_page.wait_for_function(
        "(sel) => document.querySelector(sel).classList.contains('is-copy-failed')",
        arg=selector,
    )
    # Assert
    assert (button.inner_text().strip(), "Copied" in button.inner_text()) == (
        "Copy failed",
        False,
    )


def test_an_allowed_copy_says_copied(browser, pw_base_url):
    # Arrange
    context = browser.new_context(base_url=pw_base_url)
    context.grant_permissions(["clipboard-read", "clipboard-write"], origin=pw_base_url)
    page = context.new_page()
    try:
        page.goto("/apps/tools/diff-texts/", wait_until="load")
        page.wait_for_function("() => typeof window.stxCopy === 'function'")
        # Act
        page.click("#copyBtn")
        page.wait_for_function(
            "() => document.querySelector('#copyBtn').classList.contains('is-copied')"
        )
        # Assert
        assert page.locator("#copyBtn").inner_text().strip() == "Copied"
    finally:
        context.close()
