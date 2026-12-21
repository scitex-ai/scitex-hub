"""The pane loads the open app's SKILL (``scitex_dev.skills``), for every app.

Operator, 2026-12-21 (uids 3352-3354): an app such as SERI is mostly a SKILL
and the agent decides the rest. The page's app package's ``SKILL.md`` goes in
the system text (frontmatter dropped, description kept, cut to a budget),
and the model reads the skill's other files with ``app_skill_read``.

Real files only: skill folders written under ``tmp_path`` and found through
an injected finder, and one real installed package (``scitex-cv``) found
through its real entry point.
"""

from __future__ import annotations

import itertools
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User
from django.test import override_settings

from apps.infra.llm_app.assistant import app_skill
from apps.infra.llm_app.assistant.actions import (
    ActionContext,
    candidate_actions,
    run_action,
)
from apps.infra.llm_app.assistant.app_prompt import app_prompt, join_texts
from apps.infra.llm_app.views.chat_prompt import _build_system_prompt
from apps.infra.workspace_app.registry import (
    ModuleConfig,
    register_module,
    unregister_module,
)

USER = SimpleNamespace(username="skill-owner")
APP = "skill-hook-demo"
PAGE = {"ctx_path": f"/apps/{APP}/", "ctx_title": "Demo"}
HERE = __name__
REAL = "scitex-cv"
_users = itertools.count()

SKILL_MD = """---
name: skill-hook-demo
description: |
  [WHAT] A demo app skill.
  [HOW] Read 02_quick-start first.
tags: [demo]
---

# skill-hook-demo

| File | What |
|---|---|
| 02_quick-start.md | how to start |
"""


def echo_provider(request) -> str:
    """A provider that writes back the page it was asked about."""
    return f"provider text for {request.path}"


def _skill(tmp_path, index: str = SKILL_MD, **leaves: str):
    folder = tmp_path / "_skills" / APP
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(index, encoding="utf-8")
    for name, text in leaves.items():
        (folder / name).write_text(text, encoding="utf-8")
    (tmp_path / "_skills" / "secret.md").write_text("outside", encoding="utf-8")
    return folder


def _finder(folder):
    return lambda package: folder if package == APP else None


@pytest.fixture
def skill_finder(tmp_path):
    """A finder for a tmp skill of APP with two leaf files."""
    folder = _skill(
        tmp_path,
        **{"02_quick-start.md": "start here\n", "notes.txt": "not markdown"},
    )
    return _finder(folder)


@pytest.fixture
def registered(request):
    """APP registered with the provider the test names ("" = none)."""
    register_module(
        ModuleConfig(
            name=APP,
            label="Demo",
            app_name="demo_app",
            url=f"/apps/{APP}/",
            assistant_prompt=request.param,
        )
    )
    yield
    unregister_module(APP)


# ---- the index -------------------------------------------------------------


def test_index_drops_the_frontmatter_and_keeps_the_description(skill_finder):
    # Arrange
    expected = (
        "[WHAT] A demo app skill.\n[HOW] Read 02_quick-start first.\n\n"
        "# skill-hook-demo\n\n| File | What |\n|---|---|\n"
        "| 02_quick-start.md | how to start |"
    )
    # Act
    index = app_skill.skill_index(APP, max_chars=4000, finder=skill_finder)
    # Assert
    assert index == expected


def test_an_index_without_frontmatter_is_sent_as_written(tmp_path):
    # Arrange
    finder = _finder(_skill(tmp_path, index="# plain\n\nbody\n"))
    # Act
    index = app_skill.skill_index(APP, max_chars=4000, finder=finder)
    # Assert
    assert index == "# plain\n\nbody"


def _long_index(tmp_path):
    lines = [f"line {n:03d} of the skill index" for n in range(200)]
    return _finder(_skill(tmp_path, index="\n".join(lines) + "\n")), lines


def test_a_long_index_fits_its_budget(tmp_path):
    # Arrange
    finder, _lines = _long_index(tmp_path)
    # Act
    index = app_skill.skill_index(APP, max_chars=300, finder=finder)
    # Assert
    assert len(index) <= 300


def test_a_long_index_is_cut_at_a_line_and_says_more_files_exist(tmp_path):
    # Arrange
    finder, lines = _long_index(tmp_path)
    # Act
    kept = app_skill.skill_index(APP, max_chars=300, finder=finder).rsplit("\n\n", 1)
    # Assert
    assert kept == [
        "\n".join(lines[: len(kept[0].splitlines())]),
        app_skill.trimmed_note(),
    ]


def test_the_budget_comes_from_the_setting():
    # Arrange
    configured = 1234
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_SKILL_INDEX_CHARS=configured):
        chars = app_skill.index_chars()
    # Assert
    assert chars == 1234


@pytest.mark.parametrize("package", ["no-such-skill-package", ""])
def test_an_unknown_package_has_no_skill(package):
    # Arrange
    finder = None  # the installed packages' entry points
    # Act
    index = app_skill.skill_index(package, max_chars=4000, finder=finder)
    # Assert
    assert index == ""


def test_a_folder_without_an_index_is_no_skill(tmp_path):
    # Arrange
    (tmp_path / "02_quick-start.md").write_text("x", encoding="utf-8")
    # Act
    folder = app_skill.app_skill_dir(APP, finder=_finder(tmp_path))
    # Assert
    assert folder is None


def test_a_finder_that_raises_is_no_skill():
    # Arrange
    def broken(package):
        raise RuntimeError("finder bug")

    # Act
    folder = app_skill.app_skill_dir(APP, finder=broken)
    # Assert
    assert folder is None


# ---- a real installed package ----------------------------------------------


def test_a_real_installed_package_s_skill_is_found_by_its_entry_point():
    # Arrange
    package = REAL
    # Act
    folder = app_skill.app_skill_dir(package)
    # Assert
    assert (folder.name, (folder / "SKILL.md").is_file()) == (REAL, True)


def test_the_python_name_of_a_package_finds_the_same_skill():
    # Arrange
    package = REAL.replace("-", "_")
    # Act
    folder = app_skill.app_skill_dir(package)
    # Assert
    assert folder == app_skill.app_skill_dir(REAL)


def test_a_real_skill_index_starts_with_its_description():
    # Arrange
    package = REAL
    # Act
    index = app_skill.skill_index(package, max_chars=4000)
    # Assert
    assert index.startswith("[WHAT] Small cv2-based image utilities")


# ---- one leaf file ---------------------------------------------------------


def test_a_listed_leaf_file_is_read(skill_finder):
    # Arrange
    name = "02_quick-start.md"
    # Act
    text = app_skill.skill_file(APP, name, finder=skill_finder)
    # Assert
    assert text == "start here\n"


@pytest.mark.parametrize(
    "name",
    ["../secret.md", "a/b.md", "unlisted.md", "notes.txt", "..md", "", None, 3],
)
def test_only_a_plain_listed_markdown_file_is_read(skill_finder, name):
    # Arrange
    package = APP
    # Act
    text = app_skill.skill_file(package, name, finder=skill_finder)
    # Assert
    assert text is None


def test_the_files_are_the_folder_s_markdown_files(skill_finder):
    # Arrange
    package = APP
    # Act
    names = app_skill.skill_files(package, finder=skill_finder)
    # Assert
    assert names == ["02_quick-start.md", "SKILL.md"]


# ---- the system text -------------------------------------------------------


@pytest.mark.parametrize("registered", [""], indirect=True)
def test_without_a_provider_the_app_text_is_the_skill_index(registered, skill_finder):
    # Arrange
    expected = app_skill.skill_section(APP, finder=skill_finder)
    # Act
    prompt = app_prompt(
        PAGE, USER, resolve_root=lambda c, u: None, skill_finder=skill_finder
    )
    # Assert
    assert prompt == expected


@pytest.mark.parametrize("registered", [f"{HERE}.echo_provider"], indirect=True)
def test_a_provider_s_text_is_followed_by_the_skill_index(registered, skill_finder):
    # Arrange
    expected = join_texts(
        f"provider text for /apps/{APP}/",
        app_skill.skill_section(APP, finder=skill_finder),
    )
    # Act
    prompt = app_prompt(
        PAGE, USER, resolve_root=lambda c, u: None, skill_finder=skill_finder
    )
    # Assert
    assert prompt == expected


def test_the_skill_section_names_the_app_and_the_tool(skill_finder):
    # Arrange
    package = APP
    # Act
    section = app_skill.skill_section(package, finder=skill_finder)
    # Assert
    assert section.splitlines()[:2] == [
        f"## App skill: {APP}",
        "This is the index of the app's skill. Read any file it names with "
        "the app_skill_read tool before doing that kind of work.",
    ]


def test_without_tools_the_skill_section_does_not_offer_the_tool(skill_finder):
    # Arrange
    package = APP
    # Act
    section = app_skill.skill_section(package, can_act=False, finder=skill_finder)
    # Assert
    assert "app_skill_read" not in section


def test_the_whole_skill_section_fits_its_budget(tmp_path):
    # Arrange
    finder, _lines = _long_index(tmp_path)
    # Act
    section = app_skill.skill_section(APP, max_chars=500, finder=finder)
    # Assert
    assert len(section) <= 500


@pytest.mark.django_db
def test_the_pane_on_a_real_skill_app_page_gets_the_guide_and_the_skill():
    # Arrange
    page = {"ctx_path": f"/apps/{REAL}/", "ctx_title": "CV"}
    # Act
    prompt = _build_system_prompt(page, USER, can_act=True, language="en")
    # Assert
    assert (
        prompt.startswith("You are SciTeX Cloud Agent")
        and f"\n\n## App skill: {REAL}\n" in prompt
    )


# ---- the tool --------------------------------------------------------------


def _context(page: str) -> ActionContext:
    user = User.objects.create_user(f"skill-user-{next(_users)}")
    return ActionContext(request=None, user=user, page=page)


def _skill_tool(page: str):
    found = [a for a in candidate_actions(_context(page)) if a.name == "app_skill_read"]
    return found[0] if found else None


@pytest.mark.django_db
@pytest.mark.parametrize(
    "page, offered",
    [
        (f"/apps/{REAL}/", True),  # an app whose package ships a skill
        ("/apps/no-such-skill-app/", False),  # an app without one
        ("/project/alice/eeg/", False),  # not an app page
    ],
)
def test_the_tool_is_offered_only_on_an_app_page_with_a_skill(page, offered):
    # Arrange
    expected = offered
    # Act
    tool = _skill_tool(page)
    # Assert
    assert (tool is not None) is expected


@pytest.mark.django_db
def test_the_tool_s_names_are_the_skill_s_files():
    # Arrange
    expected = app_skill.skill_files(REAL)
    # Act
    tool = _skill_tool(f"/apps/{REAL}/")
    # Assert
    assert tool.parameters["properties"]["name"]["enum"] == expected


@pytest.mark.django_db
def test_the_tool_needs_no_project_and_changes_nothing():
    # Arrange
    page = f"/apps/{REAL}/"
    # Act
    tool = _skill_tool(page)
    # Assert
    assert (tool.needs_project, tool.needs_edit, tool.needs_confirmation) == (
        False,
        False,
        False,
    )


@pytest.mark.django_db
def test_the_tool_reads_a_real_leaf_file():
    # Arrange
    ctx = _context(f"/apps/{REAL}/")
    tool = _skill_tool(ctx.page)
    # Act
    result = run_action(tool, ctx, {"name": "02_quick-start.md"})
    # Assert
    assert result.data["text"] == app_skill.skill_file(REAL, "02_quick-start.md")


def _read_whole(skill_finder_, name: str) -> list[dict]:
    ctx = ActionContext(request=None, user=USER, page=f"/apps/{APP}/")
    (tool,) = app_skill.skill_actions(ctx, finder=skill_finder_)
    parts, offset = [], 0
    while offset is not None and len(parts) < 50:
        data = run_action(tool, ctx, {"name": name, "offset": offset}).data
        parts.append(data)
        offset = data.get("next_offset")
    return parts


def test_a_long_file_comes_in_parts_that_rebuild_it(tmp_path):
    # Arrange
    body = "".join(f"段落 {n}: 長い説明の行です。\n" for n in range(120))
    finder = _finder(_skill(tmp_path, **{"10_long.md": body}))
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_RESULT_CHARS=600):
        parts = _read_whole(finder, "10_long.md")
    # Assert
    assert (len(parts) > 1, "".join(p["text"] for p in parts)) == (True, body)


def test_each_part_fits_one_tool_result(tmp_path):
    # Arrange
    body = "".join(f'line {n} with "quotes" and \\ slashes\n' for n in range(200))
    finder = _finder(_skill(tmp_path, **{"10_long.md": body}))
    # Act
    with override_settings(SCITEX_HUB_ASSISTANT_RESULT_CHARS=600):
        parts = _read_whole(finder, "10_long.md")
        sizes = [len(app_skill.ActionResult(p).for_model()) for p in parts]
    # Assert
    assert max(sizes) <= 600


def test_the_tool_refuses_a_name_outside_the_skill(skill_finder):
    # Arrange
    ctx = ActionContext(request=None, user=USER, page=f"/apps/{APP}/")
    (tool,) = app_skill.skill_actions(ctx, finder=skill_finder)
    # Act
    result = run_action(tool, ctx, {"name": "../secret.md"})
    # Assert
    assert result.data["ok"] is False
