"""Keep signup browser traffic on the local Django server."""

from contextlib import contextmanager


@contextmanager
def local_signup_page(live_server, **options):
    # Stop Playwright's event loop before Django's synchronous DB teardown.
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            page = browser.new_page(**options)
            page.route(
                "**/*",
                lambda route: (
                    route.continue_()
                    if route.request.url.startswith(live_server.url + "/")
                    else route.abort()
                ),
            )
            yield page
        finally:
            browser.close()


def add_shared_styles(page, live_server):
    """Load the shared styles where the frontend build puts them: before the page's own.

    The test server has no build, and without them a page has Bootstrap's look only.
    """
    page.evaluate(
        """(href) => new Promise((done, failed) => {
          const link = document.createElement("link");
          link.rel = "stylesheet";
          link.href = href;
          link.onload = done;
          link.onerror = failed;
          const own = document.querySelector(
            'link[href*="auth_app/css"], link[href*="css/demos"]');
          own.parentNode.insertBefore(link, own);
        })""",
        live_server.url + "/static/shared/css/common.css",
    )
