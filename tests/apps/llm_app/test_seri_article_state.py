"""On SERI's pages the AI reads what the article says now, before anything else.

Dev, 2026-12-23: asked what each version changed, a model called nothing and
repeated its own wrong answer from the conversation.
"""

import sys

import pytest

from apps.infra.llm_app.views.seri_prompt import (
    CAN_ACT_JA,
    STATE_HEADING,
    WITHHELD,
    seri_prompt,
)

ARTICLE = ".scitex/seri/articles/2027-01"
SAYS = "いちばん新しい版は v9 です。"


@pytest.fixture
def seri(tmp_path, monkeypatch):
    """A SERI whose ``article_state`` is the given function body."""

    def install(body):
        package = tmp_path / "site" / "seri" / "_django"
        package.mkdir(parents=True)
        (package.parent / "__init__.py").write_text("")
        (package / "__init__.py").write_text("")
        if body:
            (package / "assistant_state.py").write_text(
                f"def article_state(root, page_path):\n    {body}\n", encoding="utf-8"
            )
        for name in [n for n in sys.modules if n.split(".")[0] == "seri"]:
            monkeypatch.delitem(sys.modules, name)
        monkeypatch.syspath_prepend(str(tmp_path / "site"))

    yield install
    for name in [n for n in sys.modules if n.split(".")[0] == "seri"]:
        del sys.modules[name]


@pytest.fixture
def root(tmp_path):
    project = tmp_path / "project"
    (project / ARTICLE).mkdir(parents=True)
    (project / ARTICLE / "draft-9.md").write_text(SAYS, encoding="utf-8")
    return project


def test_the_state_comes_before_the_project_s_data(seri, root):
    # Arrange
    seri(f"return {ARTICLE!r}, {SAYS!r}")
    # Act
    text = seri_prompt(root, "internal", page_path="/apps/seri/articles/")
    # Assert
    assert text.index(f"{STATE_HEADING}\n{SAYS}") < text.index("検証済みデータ（これ以外")


def test_the_page_is_told_to_seri(seri, root):
    # Arrange
    seri(f"return {ARTICLE!r}, 'page ' + page_path")
    # Act
    text = seri_prompt(root, "internal", page_path="/apps/seri/articles/2027-01/")
    # Assert
    assert "page /apps/seri/articles/2027-01/" in text


@pytest.mark.guards(defect="an outside AI could read a graded article")
def test_an_ai_that_may_not_receive_the_article_gets_no_word_of_it(seri, root):
    # Arrange
    seri(f"return {ARTICLE!r}, {SAYS!r}")
    # Act
    text = seri_prompt(root, "public", page_path="/apps/seri/articles/")
    # Assert
    assert (SAYS in text, f"{STATE_HEADING}\n{WITHHELD}" in text) == (False, True)


@pytest.mark.parametrize(
    "body", ["", "return None", "raise ValueError('broken')", "return 'one value'"]
)
def test_without_a_state_the_text_goes_on_as_before(seri, root, body):
    # Arrange
    seri(body)
    # Act
    text = seri_prompt(root, "internal", page_path="/apps/seri/articles/")
    # Assert
    assert (STATE_HEADING in text, "検証済みデータ" in text) == (False, True)


@pytest.mark.parametrize("can_act", [True, False])
def test_only_an_ai_without_operations_is_told_it_cannot_change_files(root, can_act):
    # Arrange
    cannot = "ファイルを変更できない"
    # Act
    text = seri_prompt(root, "internal", can_act=can_act)
    # Assert
    assert (cannot in text, CAN_ACT_JA in text) == (not can_act, can_act)
