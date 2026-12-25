"""An installed package that nobody named public shows up on no page.

The package here is really installed (a distribution with a skill tree on the
import path) and even stands in the registry of scitex-dev, like an app made
for one customer could.
"""

from __future__ import annotations

import importlib
import sys

import pytest

from apps.infra.accounts_app.services import ai_setup_skills

APP = "app-for-one-customer"
WORDS = "words-for-one-customer"


@pytest.fixture
def customer_app(tmp_path):
    import scitex_dev

    info = tmp_path / "app_for_one_customer-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {APP}\nVersion: 1.0\nSummary: {WORDS}\n"
    )
    (info / "entry_points.txt").write_text(
        f"[scitex_dev.skills]\n{APP}=app_for_one_customer\n"
    )
    tree = tmp_path / "app_for_one_customer/_skills" / APP
    tree.mkdir(parents=True)
    (tree.parents[1] / "__init__.py").write_text("")
    (tree / "SKILL.md").write_text(
        f"---\nname: {APP}\ndescription: {WORDS}\n---\n# {WORDS}\n"
    )
    sys.path.insert(0, str(tmp_path))
    importlib.invalidate_caches()
    scitex_dev.ECOSYSTEM[APP] = {"pypi_name": APP}
    ai_setup_skills.clear_cache()
    yield APP
    del scitex_dev.ECOSYSTEM[APP]
    sys.path.remove(str(tmp_path))
    ai_setup_skills.clear_cache()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "address",
    [
        "/docs/skills/{0}/",
        "/docs/skills/{0}/index.md",
        "/docs/skills/{0}/{0}/SKILL/",
        "/docs/skills/{0}/{0}/SKILL.md",
        "/docs/skills/{0}/{0}.md",
        "/docs/skills/{0}/{0}.zip",
    ],
)
def test_its_skills_have_no_address(client, customer_app, address):
    # Arrange
    asked = address.format(customer_app)
    # Act
    response = client.get(asked)
    # Assert
    assert response.status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize(
    "address",
    [
        "/docs/skills/",
        "/docs/skills/index.md",
        "/docs/index.md",
        "/llms.txt",
        "/sitemap.xml",
    ],
)
def test_no_list_names_it(client, customer_app, address):
    # Arrange
    names = (customer_app, WORDS)
    # Act
    text = client.get(address).content.decode()
    # Assert
    assert [name for name in names if name in text] == []


@pytest.mark.django_db
def test_the_ai_setup_page_does_not_list_it(client, customer_app):
    # Arrange
    shell = {"HTTP_X_WORKSPACE_SHELL": "1"}
    # Act
    html = client.get("/ai-setup/skills/", **shell).content.decode()
    # Assert
    assert (customer_app in html, 'data-item-name="figrecipe"' in html) == (False, True)


@pytest.mark.django_db
def test_the_ai_setup_page_does_not_give_out_its_text(client, customer_app):
    # Arrange
    address = f"/ai-setup/api/item/skills/{customer_app}/"
    # Act
    said = client.get(address).json()["content"]
    # Assert
    assert said == ""


@pytest.mark.django_db
def test_once_it_is_named_public_both_pages_show_it(client, customer_app, settings):
    # Arrange: so the tests above look at a package that could be seen.
    settings.PUBLIC_SKILL_PACKAGES = (customer_app,)
    # Act
    said = client.get(f"/ai-setup/api/item/skills/{customer_app}/").json()["content"]
    page = client.get(f"/docs/skills/{customer_app}/")
    # Assert
    assert (WORDS in said, page.status_code) == (True, 200)


# EOF
