"""A newcomer without an account, person or AI agent, finds and reads the docs."""

from __future__ import annotations

import re

import pytest


def _paths(text: str) -> list:
    return re.findall(r"\]\(https?://[^/)]+(/docs/[^)]+)\)", text)


@pytest.mark.django_db
def test_every_page_of_the_text_index_opens_as_text(client):
    # Arrange
    paths = _paths(client.get("/docs/index.md").content.decode())
    # Act
    kinds = {client.get(path)["Content-Type"] for path in paths}
    # Assert
    assert (len(paths) > 20, kinds) == (True, {"text/markdown; charset=utf-8"})


@pytest.mark.django_db
@pytest.mark.parametrize(
    "language, says", [("en", "What SciTeX is"), ("ja", "SciTeX とは")]
)
def test_start_here_answers_in_the_language_of_the_address(client, language, says):
    # Arrange
    address = f"/docs/start-here.md?lang={language}"
    # Act
    response = client.get(address)
    # Assert
    assert (f"## {says}" in response.content.decode(), "Cookie" in response["Vary"]) == (
        True,
        True,
    )


@pytest.mark.django_db
def test_every_link_of_start_here_opens(client):
    # Arrange
    text = client.get("/docs/start-here.md").content.decode()
    links = re.findall(r"\]\(<?(/[^)>]+)>?\)", text)
    # Act
    broken = [
        link for link in links if client.get(link, follow=True).status_code != 200
    ]
    # Assert
    assert (len(links) > 8, broken) == (True, [])


@pytest.mark.django_db
def test_a_page_as_text_begins_with_its_title(client):
    # Arrange
    address = "/docs/overview.md"
    # Act
    first = client.get(address).content.decode().splitlines()[0]
    # Assert
    assert first == "# Welcome to SciTeX Hub"


@pytest.mark.django_db
def test_a_page_that_moved_answers_at_its_new_address(client):
    # Arrange
    address = "/docs/api-stats.md"
    # Act
    response = client.get(address)
    # Assert
    assert (response.status_code, response["Location"]) == (301, "/docs/web-api.md")


@pytest.mark.django_db
def test_an_unknown_page_is_not_found(client):
    # Arrange
    address = "/docs/no-such-page.md"
    # Act
    response = client.get(address)
    # Assert
    assert response.status_code == 404


@pytest.mark.django_db
def test_llms_txt_says_what_scitex_is_before_the_api(client):
    # Arrange
    text = client.get("/llms.txt").content.decode()
    # Act
    order = [
        text.index(part)
        for part in (
            "open-source software",
            "/docs/start-here.md",
            "/docs/skills/index.md",
            "## Web API",
        )
    ]
    # Assert
    assert order == sorted(order)


@pytest.mark.django_db
@pytest.mark.parametrize("page", ["/apps/docs/", "/docs/skills/", "/pricing/"])
def test_the_head_of_a_page_names_llms_txt(client, page):
    # Arrange
    link = 'title="llms.txt" href="/llms.txt"'
    # Act
    head = client.get(page).content.decode().split("</head>")[0]
    # Assert
    assert link in head


@pytest.mark.django_db
def test_the_sitemap_lists_the_documentation_and_the_skills(client):
    # Arrange
    wanted = [
        "/docs/start-here.md",
        "/docs/index.md",
        "/docs/skills/",
        "/docs/skills/scitex-stats/",
    ]
    # Act
    text = client.get("/sitemap.xml").content.decode()
    # Assert
    assert [path for path in wanted if f"{path}</loc>" not in text] == []


@pytest.mark.django_db
def test_the_frame_of_the_docs_is_in_the_language_of_the_reader(client):
    # Arrange
    address = "/apps/docs/?lang=ja"
    # Act
    html = client.get(address).content.decode()
    # Assert
    assert [word for word in ("分類", "項目", "Markdown をコピー", "ダウンロード") if word not in html] == []


# EOF
