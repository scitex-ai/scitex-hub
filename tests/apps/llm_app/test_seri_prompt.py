"""The AI pane on /apps/seri/: SERI skill text and the project's own numbers.

Hot-patched on dev 2026-12-16 for the SERI demo. The pane on the SERI page
gets SERI's skill text plus the selected project's verified data (survey
facts, public-data CSVs, interview transcript excerpts) instead of the
generic page guide; every other page is unchanged.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from apps.infra.llm_app.views import seri_prompt as module
from apps.infra.llm_app.views.chat_prompt import _build_system_prompt, _derive_app_name

USER = SimpleNamespace(username="seri-owner")


@pytest.mark.parametrize(
    # Not named "context": pytest-playwright owns that fixture name, and the
    # headless gate would skip the test as a browser test.
    ("page_context", "expected"),
    [
        ({"ctx_path": "/apps/seri/"}, True),
        ({"ctx_path": "/apps/seri"}, True),
        ({"ctx_path": "/apps/seri/survey?project=x"}, True),
        ({"page": "/apps/seri/"}, True),
        ({"ctx_path": "/apps/seriously/"}, False),
        ({"ctx_path": "/apps/writer/"}, False),
        ({"ctx_path": 7}, False),
        ({}, False),
    ],
)
def test_is_seri_matches_only_the_seri_page(page_context, expected):
    # Arrange
    # Act
    result = module.is_seri(page_context)
    # Assert
    assert result is expected


def test_other_pages_get_no_seri_text():
    # Arrange
    context = {"ctx_path": "/apps/writer/"}
    # Act
    prompt = module.seri_prompt(context, USER)
    # Assert
    assert prompt == ""


def test_without_a_project_the_pane_is_told_not_to_give_numbers():
    # Arrange: no project_slug, so no DB lookup happens.
    context = {"ctx_path": "/apps/seri/"}
    # Act
    prompt = module.seri_prompt(context, USER)
    # Assert
    assert (prompt.startswith(module.SERI_SKILL_JA), "数値は答えず" in prompt) == (
        True,
        True,
    )


def test_the_seri_page_replaces_the_generic_guide():
    # Arrange
    context = {"ctx_path": "/apps/seri/", "ctx_title": "SERI"}
    # Act
    prompt = _build_system_prompt(context, USER, can_act=False)
    # Assert
    assert prompt.startswith(module.SERI_SKILL_JA)


def test_project_data_is_quoted_from_the_project_files(tmp_path, monkeypatch):
    # Arrange
    stats = tmp_path / "data" / "public-data" / "estat"
    stats.mkdir(parents=True)
    (stats / "README.md").write_text("# 事業所数\n", encoding="utf-8")
    (stats / "table.csv").write_text("年,件数\n2024,123\n", encoding="utf-8")
    talk = tmp_path / "data" / "interviews" / "2026-12-01"
    talk.mkdir(parents=True)
    (talk / "README.md").write_text("# 会頭インタビュー\n", encoding="utf-8")
    (talk / "transcript.json").write_text(
        json.dumps({"segments": [{"text": "地域の"}, {"text": "賃上げが課題です。"}]}),
        encoding="utf-8",
    )
    monkeypatch.setattr(module, "project_root", lambda context, user: tmp_path)
    monkeypatch.setattr(module, "_survey_facts", lambda root: "アンケート集計: テスト")
    # Act
    prompt = module.seri_prompt({"ctx_path": "/apps/seri/"}, USER)
    # Assert
    assert [
        "公開データ「事業所数」" in prompt,
        "2024,123" in prompt,
        "取材「会頭インタビュー」" in prompt,
        "地域の賃上げが課題です。" in prompt,
        "アンケート集計: テスト" in prompt,
    ] == [True] * 5


def test_an_empty_project_says_each_source_is_missing(tmp_path):
    # Arrange
    # Act
    sources = (module._public_data(tmp_path), module._interviews(tmp_path))
    # Assert
    assert sources == ("公開データ: まだありません。", "取材: まだありません。")


def test_a_broken_transcript_is_skipped_not_raised(tmp_path):
    # Arrange
    talk = tmp_path / "data" / "interviews" / "a"
    talk.mkdir(parents=True)
    (talk / "transcript.json").write_text("{not json", encoding="utf-8")
    # Act
    text = module._interviews(tmp_path)
    # Assert
    assert text == "取材「a」（フォルダ a）"


def test_the_seri_text_is_bounded(tmp_path, monkeypatch):
    # Arrange
    big = tmp_path / "data" / "public-data"
    for index in range(20):
        entry = big / f"set{index:02d}"
        entry.mkdir(parents=True)
        (entry / "t.csv").write_text("x" * 5000, encoding="utf-8")
    monkeypatch.setattr(module, "project_root", lambda context, user: tmp_path)
    monkeypatch.setattr(module, "_survey_facts", lambda root: "")
    # Act
    prompt = module.seri_prompt({"ctx_path": "/apps/seri/"}, USER)
    # Assert
    assert len(prompt) == module.MAX_SERI_CHARS


def test_usage_from_the_panel_is_attributed_by_its_page_path(settings):
    # Arrange: the panel sends ctx_path, not page.
    settings.SCITEX_HUB_CHAT_PROJECT_API_PACKAGES = ["seri"]
    # Act
    app_name = _derive_app_name({"ctx_path": "/apps/seri/"})
    # Assert
    assert app_name == "seri"
