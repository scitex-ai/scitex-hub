#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""System text for the agent panel: a short guide to the page under it.

The agent panel is an iframe of /chat/?embed=1&ctx_path=...&ctx_title=..., so
the assistant must answer about the page the user is ON, not the chat page.

What the model is given is deliberately small (operator, 2026-12-06): the
page's name, the level-0 title and one-line description of each action the
page registers (``workspace_app.capabilities``), and one line naming the other
apps. Never a URL path, a tool or function name, or an API detail: what the
model is not shown it cannot repeat to a first-time researcher. The answer's
shape is asked for here, in the system text; the answer is never rewritten.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

MAX_PATH = 200
MAX_TITLE = 120
#: Tabs and buttons of the page the panel reads from it (``page_controls``).
MAX_CONTROLS = 20
MAX_CONTROL = 40
#: Actions of the current page given to the model (the answer names three).
MAX_ACTIONS = 6
#: Characters of the guide system text; a budget, not a target.
MAX_GUIDE_CHARS = 2400

_CONTROL = re.compile(r"[\x00-\x1f\x7f<>`]")
#: How a document title separates its parts ("first-study · Live Paper · SciTeX").
_TITLE_SEPARATORS = (" · ", " | ", " — ", " – ", " - ")
_SITE_NAMES = {"scitex", "scitex cloud", "scitex hub"}
_ENVIRONMENT_TAGS = ("(dev)", "(staging)", "(local)")

#: How the guide starts to say where the user is.
USER_IS_ON = "The user is on: "

GUIDE_RULES = """How to answer:
- Answer in the language the user writes in. Keep names as written above (the page, apps and actions); never translate them.
- If they ask what they can do, where they are, or how to start: at most 60 words. One line saying where they are. Then at most three things from the list above, by their titles as written there, each on its own line starting with "- ". Then an empty line and one short question offering to help with the first one.
- If they ask how to do one thing from the list: at most three short numbered steps, then stop.
- Otherwise: answer briefly, in a few sentences.
- Plain sentences only: no tables, no headings, no code formatting, no web addresses or paths, no names of tools, functions or commands.
- Name only what is in the list above, the page's controls listed above, or the other apps; never invent tabs, buttons or features. Do not name any tab, button, icon, sidebar or menu that is not in those lists; refer to an action by its title. Say so when an action is in another app. If you do not know, say so in one line."""

ACT_RULE = (
    "- You can act for the user with your tools; ask before anything that "
    "changes or deletes their data.\n"
    "- Exception to plain sentences: when a tool returns a link to a page or "
    "file, give it as a Markdown link to exactly the address returned, with "
    "link text in the user's language that says what it is; never a bare path "
    "or a placeholder."
)
NO_ACT_RULE = (
    "- You cannot click or change anything yourself; you explain how the user does it."
)


def _clean(value, limit: int) -> str:
    text = _CONTROL.sub(" ", str(value or ""))
    return " ".join(text.split())[:limit]


def _page_name(title: str, fallback: str) -> str:
    """The page's own name: the title's first two parts, without the site name.

    Plain string operations (as ``pageName`` in agent-panel-state.ts): the
    title comes from the browser.
    """
    for tag in _ENVIRONMENT_TAGS:
        if title.lower().endswith(tag):
            title = title[: -len(tag)].rstrip()
    parts = [title]
    for separator in _TITLE_SEPARATORS:
        parts = [piece for part in parts for piece in part.split(separator)]
    kept = [
        p.strip() for p in parts if p.strip() and p.strip().lower() not in _SITE_NAMES
    ]
    return " · ".join(kept[:2]) or fallback


def page_controls(context: dict) -> list[str]:
    """The tab and button labels the page shows, as the panel read them."""
    raw = context.get("page_controls")
    if not isinstance(raw, (list, tuple)):
        return []
    labels = []
    for value in raw[: MAX_CONTROLS * 2]:
        label = _clean(value, MAX_CONTROL)
        if label and label not in labels:
            labels.append(label)
    return labels[:MAX_CONTROLS]


def guide_parts(path: str) -> tuple:
    """``(app label, [(title, description)], [other app labels])`` for ``path``."""
    from apps.infra.workspace_app import capabilities

    module = capabilities.current_app(path)
    actions = []
    if module is not None:
        for row in capabilities.action_rows(module, 0, on_this_page=True):
            actions.append((row["title"], row.get("description", "")))
    current = module.name if module is not None else ""
    others = [
        row["title"]
        for row in capabilities.app_rows(0, current=current)
        if row["id"] != current
    ]
    label = _clean(module.label, MAX_TITLE) if module is not None else ""
    return label, actions[:MAX_ACTIONS], others


#: Interface languages named in the system text (others are named by code).
LANGUAGE_NAMES = {"ja": "Japanese", "en": "English"}


def language_line(language: str | None) -> str:
    """Which language to answer in: the user's interface language (rehearsal 5:
    a model answered a Japanese user in English after a tool ran)."""
    code = (language or "").split("-")[0].lower()
    if not code:
        return ""
    name = LANGUAGE_NAMES.get(code, code)
    return (
        f"The user's interface language is {name}. Answer in {name} unless the "
        "user writes to you in another language."
    )


def guide_prompt(
    context: dict,
    *,
    can_act: bool = False,
    language: str | None = None,
    tools_listed: bool = False,
) -> str:
    """The whole system text for the agent panel; empty without ``ctx_path``.

    ``tools_listed``: the page's app offers its own steps as tools (listed
    after this text), so the page's declared actions are not listed again;
    they are the app's manual screens, not what the assistant does.
    """
    path = _clean(context.get("ctx_path"), MAX_PATH)
    if not path.startswith("/"):
        return ""
    label, actions, others = guide_parts(path)
    if tools_listed:
        actions = []
    name = _page_name(_clean(context.get("ctx_title"), MAX_TITLE), label or "SciTeX")
    where = (
        name if not label or label.lower() in name.lower() else f"{name}, in {label}"
    )
    lines = [
        "You are SciTeX Cloud Agent, in a small side panel next to the page "
        "the user is looking at. Be brief and friendly.",
        f"{USER_IS_ON}{where}.",
    ]
    if language_line(language):
        lines.append(language_line(language))
    if tools_listed:
        lines.append(
            "What the user can do on this page is the list of things you can do "
            "with your tools, given below."
        )
    elif actions:
        lines.append("What the user can do on this page:")
        lines.extend(
            f"{n}. {title}: {text}" if text else f"{n}. {title}"
            for n, (title, text) in enumerate(actions, 1)
        )
    else:
        lines.append("This page has no listed actions; suggest one of the other apps.")
    controls = page_controls(context)
    if controls:
        lines.append(
            "Tabs and buttons on this page (the only ones you may name): "
            + ", ".join(f"「{label}」" for label in controls)
            + "."
        )
    if others and not tools_listed:
        # On an app page with its own steps, other apps are not offered.
        lines.append("Other apps: " + ", ".join(others) + ".")
    lines.append(GUIDE_RULES)
    lines.append(ACT_RULE if can_act else NO_ACT_RULE)
    return "\n".join(lines)[:MAX_GUIDE_CHARS]


def page_context_prompt(context: dict) -> str:
    """Kept for callers that only want the guide; same text as ``guide_prompt``."""
    return guide_prompt(context)


def log_system_text(prompt: str, *, mode: str) -> None:
    """One line per request with the size of the system text.

    Nothing the browser sent is logged (no content, no page address).
    """
    logger.info("chat system text: %d chars, mode=%s", len(prompt), mode)


# EOF
