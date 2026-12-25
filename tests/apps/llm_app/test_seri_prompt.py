"""The AI pane on /apps/seri/: SERI skill text and the project's own numbers.

SERI provides this text through the app-provided prompt hook (its registry
entry declares ``assistant_prompt``). The pane on the SERI page gets SERI's
skill text plus the selected project's verified data (survey facts,
public-data CSVs, interview transcript excerpts) instead of the generic page
guide; every other page is unchanged. The snapshots under ``snapshots/``
were taken from the hard-coded builder before the hook (#1596), so the
text on /apps/seri/ is unchanged byte for byte.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from apps.infra.llm_app.assistant import app_prompt
from apps.infra.llm_app.views import seri_prompt as module
from apps.infra.llm_app.views.chat_prompt import _build_system_prompt, _derive_app_name
from apps.infra.workspace_app.registry import (
    ModuleConfig,
    get_module,
    register_module,
    unregister_module,
)

USER = SimpleNamespace(username="seri-owner")
SNAPSHOTS = Path(__file__).with_name("snapshots")


@pytest.fixture
def seri_registered():
    """SERI's registry entry, as the installed plugin registers it."""
    if get_module("seri") is not None:
        yield get_module("seri")
        return
    register_module(
        ModuleConfig(
            name="seri", label="SERI", app_name="seri._django", url="/apps/seri/"
        )
    )
    yield get_module("seri")
    unregister_module("seri")


def _write_demo_project(root: Path) -> Path:
    stats = root / "data" / "public-data" / "estat"
    stats.mkdir(parents=True)
    (stats / "README.md").write_text("# 事業所数\n", encoding="utf-8")
    (stats / "table.csv").write_text("年,件数\n2024,123\n", encoding="utf-8")
    talk = root / "data" / "interviews" / "2026-12-01"
    talk.mkdir(parents=True)
    (talk / "README.md").write_text("# 会頭インタビュー\n", encoding="utf-8")
    (talk / "transcript.json").write_text(
        json.dumps({"segments": [{"text": "地域の"}, {"text": "賃上げが課題です。"}]}),
        encoding="utf-8",
    )
    return root


def test_seri_registry_entry_declares_its_prompt_provider(seri_registered):
    # Arrange
    expected = "apps.infra.llm_app.views.seri_prompt.assistant_prompt"
    # Act
    declared = seri_registered.assistant_prompt
    # Assert
    assert declared == expected


def test_seri_text_without_project_matches_snapshot(seri_registered):
    # Arrange: no project_slug, so no DB lookup happens.
    context = {"ctx_path": "/apps/seri/"}
    expected = (SNAPSHOTS / "seri_prompt_without_project.txt").read_text("utf-8")
    # Act
    prompt = _build_system_prompt(context, USER, can_act=False)
    # Assert
    assert prompt == expected


def test_seri_text_with_project_matches_snapshot(seri_registered, tmp_path):
    # Arrange: the selected project's root, as the Hub resolves it.
    root = _write_demo_project(tmp_path)
    expected = (SNAPSHOTS / "seri_prompt_with_project.txt").read_text("utf-8")
    # Act
    prompt = app_prompt.app_prompt(
        {"ctx_path": "/apps/seri/?project=x"},
        USER,
        can_act=False,
        resolve_root=lambda context, user: root,
        clearance="internal",
    )
    # Assert
    assert prompt == expected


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
def test_seri_text_appears_only_on_seri_pages(seri_registered, page_context, expected):
    # Arrange
    page_context = {**page_context, "ctx_title": "page"}
    # Act
    prompt = _build_system_prompt(page_context, USER, can_act=False)
    # Assert
    assert prompt.startswith(module.SERI_SKILL_JA) is expected


def test_without_a_project_the_pane_is_told_not_to_give_numbers():
    # Arrange
    root = None
    # Act
    prompt = module.seri_prompt(root, clearance="internal")
    # Assert
    assert "数値は答えず" in prompt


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
    text = module._interviews(tmp_path, clearance="internal")
    # Assert
    assert text == "取材「a」（フォルダ a）"


def test_the_seri_text_is_bounded(tmp_path):
    # Arrange
    big = tmp_path / "data" / "public-data"
    for index in range(20):
        entry = big / f"set{index:02d}"
        entry.mkdir(parents=True)
        (entry / "t.csv").write_text("x" * 5000, encoding="utf-8")
    # Act
    prompt = module.seri_prompt(tmp_path, clearance="internal")
    # Assert
    assert len(prompt) == module.MAX_SERI_CHARS


def test_usage_from_the_panel_is_attributed_by_its_page_path(settings):
    # Arrange: the panel sends ctx_path, not page.
    settings.SCITEX_HUB_CHAT_PROJECT_API_PACKAGES = ["seri"]
    # Act
    app_name = _derive_app_name({"ctx_path": "/apps/seri/"})
    # Assert
    assert app_name == "seri"
