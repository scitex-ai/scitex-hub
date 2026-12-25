"""The skills pages: every text readable without an account, as text and as files.

Requests go through the real URLconf and the real installed packages.
"""

from __future__ import annotations

import io
import zipfile

import pytest

from apps.infra.public_app.services import skill_library as library
from apps.infra.public_app.services.installed_skill_docs import (
    installed_skill_guides,
    is_hidden_file,
)

OWNER = "scitex-dev"


@pytest.fixture(scope="module")
def general():
    """The largest skill; most of its texts lie in folders."""
    return library.find_skill(OWNER, "general")


@pytest.fixture(scope="module")
def nested(general):
    return next(page for page in general["pages"] if "/" in page["name"])


def _files(body: bytes) -> list:
    return zipfile.ZipFile(io.BytesIO(body)).namelist()


# --------------------------------------------------------------- reading
@pytest.mark.django_db
def test_a_text_inside_a_folder_opens_at_its_address(client, nested):
    # Arrange
    address = nested["href"]
    # Act
    response = client.get(address)
    # Assert
    assert (
        response.status_code,
        'class="skills-body"' in response.content.decode(),
    ) == (
        200,
        True,
    )


@pytest.mark.django_db
def test_every_link_of_a_package_page_opens(client):
    # Arrange
    import re

    html = client.get(f"/docs/skills/{OWNER}/").content.decode()
    links = {a for a in re.findall(r'href="(/docs/skills/[^"]+)"', html)}
    own = sorted(a for a in links if a.startswith(f"/docs/skills/{OWNER}/"))
    # Act: a few of each kind, not every one of some hundred texts.
    broken = [a for a in own[::15] if client.get(a).status_code != 200]
    # Assert
    assert (len(own) > 100, broken) == (True, [])


@pytest.mark.django_db
def test_a_package_page_shows_a_text_at_once(client):
    # Arrange
    skill = library.find_skill("scitex-stats", "scitex-stats")
    # Act
    html = client.get("/docs/skills/scitex-stats/").content.decode()
    # Assert
    assert (
        'class="skills-body"' in html,
        f'href="{skill["pages"][0]["href"]}" ' in html
        and 'aria-current="page"' in html,
    ) == (True, True)


@pytest.mark.django_db
def test_the_list_of_packages_opens_for_everybody(client):
    # Arrange
    address = "/docs/skills/"
    # Act
    response = client.get(address)
    # Assert
    assert (response.status_code, b"/docs/skills/all.zip" in response.content) == (
        200,
        True,
    )


# ---------------------------------------------------------------- as text
@pytest.mark.django_db
def test_the_same_address_with_md_is_the_text_itself(client, nested):
    # Arrange
    text = library.read_installed_skill(OWNER, "general", nested["name"])["content"]
    # Act
    response = client.get(nested["href"][:-1] + ".md")
    # Assert
    assert (response["Content-Type"], response.content.decode()) == (
        "text/markdown; charset=utf-8",
        text,
    )


@pytest.mark.django_db
def test_the_page_names_its_text_in_the_head(client, nested):
    # Arrange
    link = f'<link rel="alternate" type="text/markdown" href="{nested["text_url"]}" />'
    # Act
    html = client.get(nested["href"]).content.decode()
    # Assert
    assert link in html.split("</head>")[0]


@pytest.mark.django_db
def test_a_whole_skill_as_one_text_holds_every_page(client, general):
    # Arrange
    names = [f"<!-- file: {page['name']}.md -->" for page in general["pages"]]
    # Act
    text = client.get(general["text_url"]).content.decode()
    # Assert
    assert [name for name in names if name not in text] == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    "address, says",
    [
        ("/docs/skills/index.md", "/docs/skills/scitex-stats/index.md"),
        (
            "/docs/skills/scitex-stats/index.md",
            "/docs/skills/scitex-stats/scitex-stats/SKILL.md",
        ),
    ],
)
def test_the_lists_are_text_too(client, address, says):
    # Arrange
    # Act
    response = client.get(address)
    # Assert
    assert (response.status_code, says in response.content.decode()) == (200, True)


# --------------------------------------------------------------- downloads
@pytest.mark.django_db
def test_a_skill_downloads_with_all_its_files(client, general):
    # Arrange
    wanted = {f"general/{page['name']}.md" for page in general["pages"]}
    # Act
    files = set(_files(client.get(general["archive_url"]).content))
    # Assert
    assert (wanted - files, "README.md" in files) == (set(), True)


@pytest.mark.django_db
def test_all_skills_download_as_one_file(client):
    # Arrange
    wanted = {"scitex-stats/SKILL.md", "figrecipe/SKILL.md", "general/SKILL.md"}
    # Act
    response = client.get("/docs/skills/all.zip")
    # Assert
    assert (
        wanted - set(_files(response.content)),
        response["Content-Disposition"],
    ) == (
        set(),
        'attachment; filename="scitex-skills.zip"',
    )


def test_a_download_is_the_same_each_time(general):
    # Arrange
    first = library._archive([general])
    # Act
    second = library._archive([general])
    # Assert
    assert first == second


# ------------------------------------------------------- only what is public
@pytest.mark.django_db
@pytest.mark.parametrize(
    "address",
    [
        "/docs/skills/{0}/",
        "/docs/skills/{0}/index.md",
        "/docs/skills/{0}/{0}.zip",
        "/docs/skills/{0}/{0}.md",
        "/docs/skills/{0}/{0}/SKILL/",
        "/docs/skills/{0}/{0}/SKILL.md",
    ],
)
def test_a_package_that_is_not_named_public_is_not_there(client, settings, address):
    # Arrange: installed, but only this setting makes it public.
    owner = "scitex-core"
    settings.PUBLIC_SKILL_PACKAGES = ()
    # Act
    response = client.get(address.format(owner))
    # Assert
    assert response.status_code == 404


def test_the_list_leaves_out_what_is_not_named_public(settings):
    # Arrange
    settings.PUBLIC_SKILL_PACKAGES = ()
    # Act
    names = {row["name"] for row in library.public_packages()}
    # Assert
    assert ("scitex-core" in names, "scitex-stats" in names) == (False, True)


HOUSE = "scitex-notification"


@pytest.mark.django_db
@pytest.mark.parametrize("end", ["/", ".md"])
def test_a_hidden_text_is_not_there(client, end):
    # Arrange: installed and in a public package, but listed in the settings.
    address = f"/docs/skills/{HOUSE}/{HOUSE}/21_notice-filing{end}"
    # Act
    response = client.get(address)
    # Assert
    assert response.status_code == 404


@pytest.mark.django_db
def test_nothing_names_a_hidden_text(client):
    # Arrange
    root = f"/docs/skills/{HOUSE}"
    places = [f"{root}/", f"{root}/index.md", "/llms.txt", "/llms-full.txt", "/sitemap.xml"]
    # Act
    named = [p for p in places if "21_notice-filing/" in client.get(p).content.decode()
             or "21_notice-filing.md)" in client.get(p).content.decode()]
    # Assert
    assert named == []


def test_a_download_leaves_hidden_texts_out():
    # Arrange
    skill = library.find_skill(HOUSE, HOUSE)
    # Act
    files = set(library.skill_files(skill))
    # Assert
    assert ("SKILL.md" in files, "21_notice-filing.md" in files) == (True, False)


def test_no_shown_text_shows_a_machine_or_a_home_folder_of_ours(settings):
    # Arrange
    import re

    skills = [
        skill
        for row in library.public_packages()
        if installed_skill_guides(row["name"])["entries"]
        for skill in library.package_skills(row["name"])
    ]
    # Act
    found = [
        f"{skill['namespace']}/{name}"
        for skill in skills
        for name, body in library.skill_files(skill).items()
        if any(re.search(m, body.decode(errors="replace")) for m in settings.HIDDEN_SKILL_MARKS)
    ]
    # Assert
    assert (len(skills) > 30, found) == (True, [])


def test_a_word_of_the_deployment_hides_a_text(settings):
    # Arrange
    settings.HIDDEN_SKILL_MARKS = (r"(?i)\bword\b",)
    # Act
    hidden = [is_hidden_file("a", "b", body) for body in (b"One Word here", b"swords")]
    # Assert
    assert hidden == [True, False]


@pytest.mark.django_db
def test_a_skill_shipped_beside_the_main_one_can_be_read(client):
    # Arrange
    address = "/docs/skills/scitex-hub/scitex-hub-project/SKILL/"
    # Act
    response = client.get(address)
    # Assert
    assert response.status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("name", ["../outside", "a/../../b", "SKILL.md/x", "nothing"])
def test_a_name_that_is_not_listed_is_not_found(client, name):
    # Arrange
    address = f"/docs/skills/{OWNER}/general/{name}/"
    # Act
    response = client.get(address)
    # Assert
    assert response.status_code == 404


# --------------------------------------------------------- the shown text
def _shown(content: str, name="01_a/02_b") -> str:
    pages = [
        {"name": "SKILL", "href": "/S/"},
        {"name": "01_a/03_c", "href": "/C/"},
        {"name": "01_a/02_b", "href": "/B/"},
    ]
    return str(library.page_html({"pages": pages}, {"name": name, "content": content}))


@pytest.mark.parametrize(
    "link, shown",
    [
        ("03_c.md", 'href="/C/"'),
        ("../SKILL.md#x", 'href="/S/"'),
        ("https://example.org/a.md", 'href="https://example.org/a.md"'),
    ],
)
def test_a_link_to_another_text_opens_its_page(link, shown):
    # Arrange
    content = f"[there]({link})"
    # Act
    html = _shown(content)
    # Assert
    assert shown in html


def test_a_link_to_a_file_without_a_page_is_no_dead_link():
    # Arrange
    content = "[script](run.py)"
    # Act
    html = _shown(content)
    # Assert
    assert ("href" in html, "script" in html) == (False, True)


def test_a_word_in_angle_brackets_is_shown_and_never_a_tag():
    # Arrange
    content = "---\nname: x\n---\nRun <name> and <script>alert(1)</script>"
    # Act
    html = _shown(content)
    # Assert
    assert ("&lt;name&gt;" in html, "<script" in html, "name: x" in html) == (
        True,
        False,
        False,
    )


# EOF
