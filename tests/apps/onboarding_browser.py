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
