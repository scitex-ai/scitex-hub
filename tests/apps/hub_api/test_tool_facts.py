"""Every operation this Hub serves says what it is about, needs, makes and changes."""

import pytest
from django.test import Client

from apps.infra.hub_api import tool_facts
from apps.infra.public_app.services import api_catalog


def _entries() -> list[dict]:
    return [e for p in api_catalog.packages() for e in p["operations"]]


def _facts(operation_id: str) -> dict:
    return next(e["facts"] for e in _entries() if e["operation_id"] == operation_id)


@pytest.mark.django_db
def test_every_operation_of_the_hub_is_described():
    # Arrange
    served = [e["operation_id"] for e in _entries() if e["package"] == "hub"]
    # Act
    missing = tool_facts.undescribed(served)
    # Assert
    assert (len(served) > 40, missing) == (True, [])


def test_a_new_operation_of_a_package_has_the_facts_of_its_package():
    # Arrange
    new = "stats.just-released.run"
    # Act
    facts = tool_facts.of(
        new, access="read", compute_cost="standard", project_scoped=False
    )
    # Assert
    assert (facts.about, facts.makes) == (("statistic",), ("statistic",))


@pytest.mark.django_db
def test_the_facts_use_the_words_that_are_explained():
    # Arrange
    entries = _entries()
    # Act
    used = {
        word
        for entry in entries
        for key in ("about", "needs", "makes")
        for word in entry["facts"][key]
    }
    # Assert
    assert used - set(tool_facts.WORDS) == set()


def test_the_words_of_a_claim_are_clews_own():
    # Arrange
    from scitex_clew._claim._model import CLAIM_TYPES

    # Act
    ours = set(tool_facts.WORDS)
    # Assert
    assert {"statistic", "figure", "table"} == ours & set(CLAIM_TYPES)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "operation, changes, cost, undo",
    [
        ("hub.files.list", "nothing", "free", None),
        ("hub.files.create", "project", "free", True),
        ("hub.files.delete", "project", "free", False),
        ("hub.submissions.create", "others", "free", True),
        ("hub.tokens.create", "account", "free", True),
        ("stats.tests.run", "nothing", "compute", None),
        ("web.searches.create", "nothing", "money", None),
    ],
)
def test_what_an_operation_changes_and_costs(operation, changes, cost, undo):
    # Arrange
    facts = _facts(operation)
    # Act
    said = (facts["changes"], facts["cost"], facts.get("undo"))
    # Assert
    assert said == (changes, cost, undo)


@pytest.mark.django_db
def test_the_short_text_for_agents_says_needs_and_makes():
    # Arrange
    text = Client().get("/llms.txt").content.decode()
    # Act
    line = next(row for row in text.splitlines() if "`stats.tests.run`" in row)
    # Assert
    assert line.endswith("[needs table; makes statistic; compute]")


@pytest.mark.django_db
def test_the_short_text_for_agents_explains_the_words():
    # Arrange
    text = Client().get("/llms.txt").content.decode()
    # Act
    section = text[text.index("## Words") : text.index("## Docs")]
    # Assert
    assert [word for word in tool_facts.WORDS if f"`{word}`" not in section] == []


@pytest.mark.parametrize(
    "name, changes, about, makes",
    [
        ("figrecipe_plt_bar", True, ("figure",), ("figure", "file")),
        ("figrecipe_diagram_create", True, ("figure",), ("figure",)),
        ("scholar_search_papers", False, ("citation",), ()),
    ],
)
def test_a_tool_of_the_workspace_is_described_by_its_name(name, changes, about, makes):
    # Arrange
    given = changes
    # Act
    facts = tool_facts.of_workspace_tool(name, changes=given)
    # Assert
    assert (facts.about, facts.makes) == (about, makes)


# EOF
