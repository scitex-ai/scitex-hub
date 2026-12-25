"""The question before a page step, in Chromium with the real script.

Run with declared browser test dependencies and installed Chromium. The page is
a local file; no live app, account or model is used.
"""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]

ENTRY = """
import { runUIActions } from '@/components/ui-action/index';
window.steps = (steps) => {
  window.ended = null;
  void runUIActions({ steps, delay_ms: 0 }, 'ai').then((all) => (window.ended = all));
};
"""
BUILD = """
import { createRequire } from 'node:module';
const { build } = createRequire(import.meta.url)('esbuild');
await build({stdin:{contents:process.argv[1],resolveDir:process.cwd()},outfile:process.argv[2],
 bundle:true,format:'iife',alias:{'@':process.cwd()+'/static/shared/ts'},logLevel:'silent'});
"""
# The page tries to hide the question and to stand above it.
PAGE = """<!doctype html><meta charset="utf-8"><style>
stx-step-question, dialog { display: none !important; opacity: 0 !important; }
#cover { position: fixed; inset: 0; z-index: 2147483647; background: #fff; pointer-events: none; }
</style><h1>Project</h1>
<button id="del" onclick="window.pressed = (window.pressed || 0) + 1">Delete project</button>
<div id="cover">Cover</div><script src="steps.js"></script>"""
CLICK = [{"action": "click", "selector": "#del"}]


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    folder = tmp_path_factory.mktemp("page-steps")
    subprocess.run(
        ["node", "--input-type=module", "-e", BUILD, ENTRY, str(folder / "steps.js")],
        cwd=ROOT,
        check=True,
        timeout=60,
    )
    (folder / "index.html").write_text(PAGE, encoding="utf-8")
    return (folder / "index.html").as_uri()


@pytest.fixture
def asked(site, browser):
    """A page on which a step has just asked to press the button."""
    context = browser.new_context()
    page = context.new_page()
    page.goto(site)
    page.evaluate("(steps) => window.steps(steps)", CLICK)
    page.get_by_role("dialog").wait_for()
    yield page
    context.close()


def outcome(page):
    page.wait_for_function("window.ended !== null")
    return page.evaluate("[window.ended, window.pressed || 0]")


def test_the_question_is_seen_above_a_page_that_covers_it(asked):
    # Arrange
    yes = asked.get_by_role("button", name="Yes, this once")
    box = yes.bounding_box()
    # Act
    on_top = asked.evaluate(
        "([x, y]) => document.elementFromPoint(x, y).localName",
        [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2],
    )
    # Assert
    assert on_top == "stx-step-question"


def test_a_yes_of_the_person_presses_the_button_once(asked):
    # Arrange
    yes = asked.get_by_role("button", name="Yes, this once")
    # Act
    yes.click()
    # Assert
    assert outcome(asked) == [True, 1]


@pytest.mark.parametrize("key", ["Escape", "Enter", "Space"])
def test_a_key_pressed_without_reading_is_a_no(asked, key):
    # Arrange
    asked.wait_for_timeout(800)
    # Act
    asked.keyboard.press(key)
    # Assert
    assert outcome(asked) == [False, 0]


def test_a_step_does_not_answer_the_question(asked):
    # Arrange
    asked.wait_for_timeout(800)
    reach = ["stx-step-question", "stx-step-question button", "dialog button"]
    # Act
    asked.evaluate(
        "(steps) => window.steps(steps)",
        [{"action": "click", "selector": selector} for selector in reach],
    )
    asked.wait_for_timeout(300)
    # Assert
    assert (
        asked.get_by_role("dialog").count(),
        asked.evaluate("window.pressed || 0"),
    ) == (1, 0)


def test_a_new_page_is_a_no(asked):
    # Arrange
    asked.wait_for_timeout(800)
    # Act
    asked.reload()
    # Assert
    assert (
        asked.get_by_role("dialog").count(),
        asked.evaluate("window.pressed || 0"),
    ) == (0, 0)
