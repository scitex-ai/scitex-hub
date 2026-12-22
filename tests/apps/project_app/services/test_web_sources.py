"""A web page is read and kept in the project as a source.

The pages come from a real HTTP server on this machine. The Hub's own fetcher
refuses such an address (that is its job, tested first), so the other tests
hand :func:`read_page` a plain ``requests`` fetch.
"""

import http.server
import json
import threading
from datetime import datetime, timezone

import pytest
import requests

from apps.infra.project_app.services import web_sources as ws

PAGE = """<!doctype html><html><head>
<title>Prices in November | Office</title>
<meta property="og:title" content="Prices in November">
<meta property="og:site_name" content="Statistics Office">
<meta property="article:published_time" content="2026-12-18T08:30:00+09:00">
<script>var hidden = "script text";</script></head><body>
<nav>Home About</nav>
<main><h1>Prices in November</h1>
<p>Consumer prices rose <b>2.9%</b>
from a year earlier.</p>
<table><tr><td>Food</td><td>4.1</td></tr></table></main>
<footer>Contact us</footer></body></html>"""
NOW = datetime(2026, 12, 22, 11, 45, tzinfo=timezone.utc)


class _Site(http.server.BaseHTTPRequestHandler):
    pages: dict = {}

    def do_GET(self):  # noqa: N802
        status, kind, body = self.pages.get(self.path, (404, "text/html", b""))
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


@pytest.fixture
def site():
    """``(address, pages)`` of a server whose pages the test may change."""
    pages = {"/prices": (200, "text/html; charset=utf-8", PAGE.encode())}
    handler = type("Site", (_Site,), {"pages": pages})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", pages
    server.shutdown()
    server.server_close()


@pytest.fixture
def read(site):
    """Read a page of the site as if it stood at https://stats.example."""
    address, _pages = site

    def fetch(url, **kwargs):
        response = requests.get(
            url.replace("https://stats.example", address), stream=True, **kwargs
        )
        response.url = url
        return response

    return lambda path="/prices": ws.read_page(
        f"https://stats.example{path}", fetch=fetch, now=NOW
    )


@pytest.mark.parametrize(
    "address",
    [
        "http://127.0.0.1/",
        "http://169.254.169.254/latest/",
        "file:///etc/passwd",
        "https://user:secret@example.com/",
        "http://example.com:3000/",
        "example.com",
        "",
    ],
)
def test_an_address_that_is_not_a_public_page_is_refused(address):
    # Arrange
    given = address
    # Act
    # Assert
    with pytest.raises(ws.WebSourceError):
        ws.read_page(given)


def test_the_text_is_the_pages_content(read):
    # Arrange
    expected = "Prices in November\n\nConsumer prices rose 2.9%\nfrom a year earlier.\n\nFood 4.1"
    # Act
    page = read()
    # Assert
    assert page.text == expected


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("title", "Prices in November"),
        ("publisher", "Statistics Office"),
        ("published_at", "2026-12-18T08:30:00+09:00"),
        ("author", ""),
        ("retrieved_at", "2026-12-22T11:45:00Z"),
    ],
)
def test_what_the_page_states_is_kept_and_nothing_is_guessed(read, name, value):
    # Arrange
    page = read()
    # Act
    stated = getattr(page, name)
    # Assert
    assert stated == value


def test_a_japanese_page_in_an_old_encoding_is_read(site, read):
    # Arrange
    body = "<html><body><p>物価は上昇した。</p></body></html>".encode("shift_jis")
    site[1]["/sjis"] = (200, "text/html; charset=Shift_JIS", body)
    # Act
    page = read("/sjis")
    # Assert
    assert page.text == "物価は上昇した。"


@pytest.mark.parametrize(
    ("status", "kind", "body"),
    [
        (404, "text/html", b"<p>gone</p>"),
        (200, "application/zip", b"PK"),
        (200, "text/html", b"<html><body><script>app()</script></body></html>"),
        (200, "application/pdf", b"not a pdf"),
    ],
    ids=["missing", "other kind", "no text", "broken pdf"],
)
def test_a_page_that_cannot_be_read_says_so(site, read, status, kind, body):
    # Arrange
    site[1]["/x"] = (status, kind, body)
    # Act
    # Assert
    with pytest.raises(ws.WebSourceError):
        read("/x")


def test_a_page_larger_than_the_limit_is_refused(site, read):
    # Arrange
    site[1]["/big"] = (200, "text/plain", b"a" * (ws.MAX_BYTES + 1))
    # Act
    # Assert
    with pytest.raises(ws.WebSourceError, match="larger"):
        read("/big")


def test_the_page_is_kept_with_its_text_and_record(read, tmp_path):
    # Arrange
    page = read()
    # Act
    kept = ws.keep(tmp_path, page)
    # Assert
    names = {p.name for p in (tmp_path / kept.folder).iterdir()}
    assert names == {"page.html", "page.txt", "source.json"}


def test_the_folder_names_the_day_and_the_page(read, tmp_path):
    # Arrange
    page = read()
    # Act
    kept = ws.keep(tmp_path, page)
    # Assert
    assert kept.folder == "data/web-sources/2026-12-22-stats-example-prices-in-november"


def test_a_quote_is_found_again_at_its_place(read, tmp_path):
    # Arrange
    page = read()
    # Act
    kept = ws.keep(tmp_path, page, ["rose 2.9% from a year earlier"])
    # Assert
    place = kept.record["excerpts"][0]
    text = (tmp_path / kept.folder / "page.txt").read_text()
    assert text[place["start"] : place["end"]] == place["text"]


def test_words_the_page_does_not_say_are_reported(read, tmp_path):
    # Arrange
    page = read()
    # Act
    kept = ws.keep(tmp_path, page, ["prices fell"])
    # Assert
    assert (kept.not_found, kept.record["excerpts"]) == (("prices fell",), [])


def test_the_same_page_is_the_same_source(read, tmp_path):
    # Arrange
    first = ws.keep(tmp_path, read())
    # Act
    second = ws.keep(tmp_path, read(), ["Food"])
    # Assert
    assert (second.folder, second.created) == (first.folder, False)


def test_a_quote_added_later_is_kept_too(read, tmp_path):
    # Arrange
    ws.keep(tmp_path, read(), ["2.9%"])
    # Act
    kept = ws.keep(tmp_path, read(), ["Food"])
    # Assert
    record = json.loads((tmp_path / kept.folder / "source.json").read_text())
    assert [e["text"] for e in record["excerpts"]] == ["2.9%", "Food"]


def test_a_changed_page_is_a_new_source(site, read, tmp_path):
    # Arrange
    first = ws.keep(tmp_path, read())
    changed = PAGE.replace("2.9%", "3.0%").encode()
    site[1]["/prices"] = (200, "text/html; charset=utf-8", changed)
    # Act
    second = ws.keep(tmp_path, read())
    # Assert
    assert second.folder == f"{first.folder}-2"


def test_nothing_is_written_through_a_link_out_of_the_project(read, tmp_path):
    # Arrange
    outside, project = tmp_path / "outside", tmp_path / "project"
    outside.mkdir()
    project.mkdir()
    (project / "data").symlink_to(outside)
    # Act
    # Assert
    with pytest.raises(ws.WebSourceError):
        ws.keep(project, read())
