#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: config/settings/settings_chat.py
"""Campaign chat and SciTeX-funded chat settings.

Split out of settings_shared, which star-imports it at the same point, so the
override order of every environment module is unchanged.
"""

import json

from config._env import getenv_with_legacy_alias as _getenv_alias

# Provider API bases approved by this deployment. The browser displays them
# before a prompt or its context can be sent.
SCITEX_HUB_AI_CHAT_ENDPOINTS = json.loads(
    _getenv_alias("SCITEX_HUB_AI_CHAT_ENDPOINTS", "{}") or "{}"
)

# Use the SDK's SCITEX_APP_LLM_* destination for all Workspace assistant requests.
SCITEX_HUB_MANAGED_ASSISTANT_ENABLED = (
    _getenv_alias("SCITEX_HUB_MANAGED_ASSISTANT_ENABLED", "false") or "false"
).lower() in ("1", "true", "yes", "on")

# With the managed assistant on: a user for whom no destination is listed asks
# with their own key or the free messages, as on a deployment without it. Off, such
# a user is refused.
SCITEX_HUB_ASSISTANT_OWN_KEYS_ELSE = (
    _getenv_alias("SCITEX_HUB_ASSISTANT_OWN_KEYS_ELSE", "false") or "false"
).lower() in ("1", "true", "yes", "on")

# More AI destinations the user may switch to in the assistant pane (JSON
# list; see apps/infra/llm_app/assistant/destinations.py). Keys are named by
# environment variable (api_key_env), never written here.
SCITEX_HUB_ASSISTANT_DESTINATIONS = (
    _getenv_alias("SCITEX_HUB_ASSISTANT_DESTINATIONS", "[]") or "[]"
)
# The name the pane shows for the SDK's configured destination ("" = provider
# · model), and whether that endpoint accepts tool calls (app actions).
SCITEX_HUB_ASSISTANT_DEFAULT_LABEL = _getenv_alias(
    "SCITEX_HUB_ASSISTANT_DEFAULT_LABEL", ""
)
# The levels of material grades this host uses, as the JSON list that
# scitex_sdk.grades.use_levels takes: steps from 1 to 8, lowest to highest,
# with the host's own names. "" = public (1), internal (4), confidential (8).
# UNMARKED: the id of the level of a material nobody graded ("" = the second).
# Read once at start-up; a bad list stops the start. An id stays as it is once
# used: projects' files hold it (docs/development/assistant-actions.md, 3b).
SCITEX_HUB_GRADE_LEVELS = _getenv_alias("SCITEX_HUB_GRADE_LEVELS", "") or ""
SCITEX_HUB_GRADE_UNMARKED = _getenv_alias("SCITEX_HUB_GRADE_UNMARKED", "") or ""
# The highest material grade that endpoint may receive: a level's id or a
# step from 1 to 8 ("" or anything else: the lowest only).
SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE = _getenv_alias(
    "SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE", ""
)
SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS = (
    _getenv_alias("SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS", "false") or "false"
).lower() in ("1", "true", "yes", "on")
# The default destination is a model of our own: nobody pays per token, so its
# replies get the larger limit below. An entry of DESTINATIONS says it with
# "self_hosted": true.
SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED = (
    _getenv_alias("SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED", "false") or "false"
).lower() in ("1", "true", "yes", "on")
# Output tokens of one reply of such a model, its thinking included
# (apps/infra/llm_app/assistant/reply_limit.py). Paid models are not touched by it.
SCITEX_HUB_ASSISTANT_SELF_HOSTED_REPLY_TOKENS = int(
    _getenv_alias(
        "SCITEX_HUB_ASSISTANT_SELF_HOSTED_REPLY_TOKENS", "16384"
    )  # pragma: allowlist secret -- output-token count, not a credential
    or "16384"
)
# Modules contributing assistant actions (each exposes ACTIONS); see
# docs/development/assistant-actions.md. Comma-separated; empty = the built-in list.
SCITEX_HUB_ASSISTANT_ACTION_MODULES = tuple(
    name.strip()
    for name in (
        _getenv_alias("SCITEX_HUB_ASSISTANT_ACTION_MODULES", "")
        or "apps.workspace.writer_app.assistant_actions,"
        "apps.workspace.live_paper_app.assistant_actions"
    ).split(",")
    if name.strip()
)
# The Hub's own operations (the hub dock, as hosted MCP serves them) the pane
# offers on every page, as comma-separated operation-id patterns; empty =
# hub.projects.*, hub.files.* (apps/infra/llm_app/assistant/hub_operations.py).
SCITEX_HUB_ASSISTANT_HUB_OPERATIONS = tuple(
    name.strip()
    for name in (_getenv_alias("SCITEX_HUB_ASSISTANT_HUB_OPERATIONS", "") or "").split(
        ","
    )
    if name.strip()
)
# Shared SciTeX operations (the scitex.apis operations this Hub admits:
# scholar, stats, figrecipe ...) the pane offers, per app page, as JSON
# {"<app>": [operation-id patterns], "*": [...]}; an app not listed gets "*".
# Empty = none. It was opt-in because each offered tool was re-sent every round;
# an AI that searches its tools (SCITEX_HUB_ASSISTANT_FIND_TOOLS) is sent none of
# them until it looks for one (apps/infra/llm_app/assistant/shared_operations.py). Operations matching
# CONFIRM_OPERATIONS (comma-separated; empty = compute.*) run only after the
# user confirms in the pane.
SCITEX_HUB_ASSISTANT_APP_TOOLS = json.loads(
    _getenv_alias("SCITEX_HUB_ASSISTANT_APP_TOOLS", "{}") or "{}"
)
SCITEX_HUB_ASSISTANT_CONFIRM_OPERATIONS = tuple(
    name.strip()
    for name in (
        _getenv_alias("SCITEX_HUB_ASSISTANT_CONFIRM_OPERATIONS", "") or ""
    ).split(",")
    if name.strip()
)
# SciTeX tools run in the user's Apptainer container for the selected project
# (`scitex mcp start` there; apps/infra/llm_app/assistant/container_operations.py).
# ENABLED is the kill switch (default on; off: none offered, and the model is
# told figure tools are switched off on this server). GROUPS: the tool-name
# prefixes offered (comma-separated; empty = plt, figrecipe, writer, clew,
# dataset, scholar, io, stats, session, template, introspect, notebook; hub,
# cloud and the fleet/ops groups are never offered). Every page offers the
# figure tools (figrecipe_*, plt_*), plus the tools whose names match its app's
# APP_TOOLS patterns. TIMEOUT: one call's
# limit. CONFIRM_VERBS: tool-name verbs that wait for the user's Confirm
# (comma-separated; empty = delete, remove, clean, purge, reset, run, exec,
# execute, submit, kill, cancel, push, publish, send, upload).
SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED = (
    _getenv_alias("SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED", "true") or "true"
).lower() in ("1", "true", "yes", "on")
SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS = tuple(
    name.strip().lower()
    for name in (
        _getenv_alias("SCITEX_HUB_ASSISTANT_CONTAINER_GROUPS", "")
        or "plt,figrecipe,writer,clew,dataset,scholar,io,stats,session,template,"
        "introspect,notebook"
    ).split(",")
    if name.strip()
)
SCITEX_HUB_ASSISTANT_CONTAINER_TIMEOUT_SECONDS = int(
    _getenv_alias("SCITEX_HUB_ASSISTANT_CONTAINER_TIMEOUT_SECONDS", "180") or "180"
)
SCITEX_HUB_ASSISTANT_CONTAINER_CONFIRM_VERBS = tuple(
    name.strip().lower()
    for name in (
        _getenv_alias("SCITEX_HUB_ASSISTANT_CONTAINER_CONFIRM_VERBS", "") or ""
    ).split(",")
    if name.strip()
)
# Characters of the SciTeX skills index put in the pane's system text (one
# line per skill read this turn, FigRecipe's pages); the model reads the pages
# with the skill_read tool (apps/infra/llm_app/assistant/skill_reader.py).
SCITEX_HUB_ASSISTANT_SKILL_INDEX_CHARS = int(
    _getenv_alias("SCITEX_HUB_ASSISTANT_SKILL_INDEX_CHARS", "3200") or "3200"
)
# Skill reads per turn (outside SCITEX_HUB_ASSISTANT_MAX_STEPS) and the
# characters of one skill page's result (assistant/skill_budget.py).
SCITEX_HUB_ASSISTANT_SKILL_READS_PER_TURN = int(
    _getenv_alias("SCITEX_HUB_ASSISTANT_SKILL_READS_PER_TURN", "4") or "4"
)
SCITEX_HUB_ASSISTANT_SKILL_RESULT_CHARS = int(
    _getenv_alias("SCITEX_HUB_ASSISTANT_SKILL_RESULT_CHARS", "6500") or "6500"
)
# An AI with a small limit per minute (an entry without context_tokens or
# result_chars) gets four whole steps in place of the long list of tools
# (llm_app/assistant/small_tools). "false" gives it the list again.
SCITEX_HUB_ASSISTANT_SMALL_TOOLS = (
    _getenv_alias("SCITEX_HUB_ASSISTANT_SMALL_TOOLS", "true") or "true"
).lower() in ("1", "true", "yes", "on")
# A large AI (its context size is known) gets a few tools, the same in every
# request, and finds the others with find_tools (llm_app/assistant/tool_search.py).
# "false" sends it the tools that fit each message instead.
SCITEX_HUB_ASSISTANT_FIND_TOOLS = (
    _getenv_alias("SCITEX_HUB_ASSISTANT_FIND_TOOLS", "true") or "true"
).lower() in ("1", "true", "yes", "on")
# Limits of one assistant turn that runs app actions: actions per turn, the
# wait for one action, and the whole turn (seconds). An app page's scitex.apis
# operations are offered too when SCITEX_HUB_CHAT_PROJECT_API_PACKAGES lists
# the package; verbs in CONFIRM_VERBS (comma-separated; empty = delete, remove,
# purge, clean, archive, revoke, reset, restore, rollback, uninstall) run only
# after the user confirms in the pane.
SCITEX_HUB_ASSISTANT_MAX_STEPS = int(
    _getenv_alias("SCITEX_HUB_ASSISTANT_MAX_STEPS", "8") or "8"
)
SCITEX_HUB_ASSISTANT_STEP_TIMEOUT_SECONDS = int(
    _getenv_alias("SCITEX_HUB_ASSISTANT_STEP_TIMEOUT_SECONDS", "120") or "120"
)
# The longest wait for one step that declares a longer duration (an app
# operation's compute_cost "standard" = 300 s, "heavy" = this cap). A step still
# working past its wait is reported as still running, never as failed.
SCITEX_HUB_ASSISTANT_STEP_MAX_TIMEOUT_SECONDS = int(
    _getenv_alias("SCITEX_HUB_ASSISTANT_STEP_MAX_TIMEOUT_SECONDS", "600") or "600"
)
SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS = int(
    _getenv_alias("SCITEX_HUB_ASSISTANT_TURN_TIMEOUT_SECONDS", "600") or "600"
)
# The SciTeX-way gates (docs/development/assistant-gates.md): lint findings of
# the code a container tool wrote shown to the model per step, and how often
# the finish gate asks the same model again before the reply is shown with
# the unmet checks said (0 = never ask again).
SCITEX_HUB_ASSISTANT_LINT_FEEDBACK_LINES = int(
    _getenv_alias("SCITEX_HUB_ASSISTANT_LINT_FEEDBACK_LINES", "12") or "12"
)
SCITEX_HUB_ASSISTANT_FINISH_GATE_ROUNDS = int(
    _getenv_alias("SCITEX_HUB_ASSISTANT_FINISH_GATE_ROUNDS", "2") or "2"
)
SCITEX_HUB_ASSISTANT_CONFIRM_VERBS = tuple(
    name.strip()
    for name in (_getenv_alias("SCITEX_HUB_ASSISTANT_CONFIRM_VERBS", "") or "").split(
        ","
    )
    if name.strip()
)

# Campaign Chat Mode
SCITEX_HUB_CAMPAIGN_ANTHROPIC_API_KEY = _getenv_alias(
    "SCITEX_HUB_CAMPAIGN_ANTHROPIC_API_KEY", ""
)
SCITEX_HUB_CAMPAIGN_MODEL = _getenv_alias(
    "SCITEX_HUB_CAMPAIGN_MODEL", "claude-haiku-4-5-20251001"
)
SCITEX_HUB_CAMPAIGN_DAILY_LIMIT = _getenv_alias("SCITEX_HUB_CAMPAIGN_DAILY_LIMIT", "10")

# SciTeX-funded Chat. Enabled is the operator kill switch: when false, the
# funded path cannot reserve quota or contact a provider. Provider/model/caps
# intentionally have no useful defaults; enabling an incomplete configuration
# fails closed in funded_chat.config rather than silently selecting a model.
# Questions of signed-out visitors on /demo/, out of the same money and caps:
# off unless switched on; per network address and for all of them, per UTC day.
SCITEX_VISITOR_QUESTIONS_ENABLED = (
    _getenv_alias("SCITEX_VISITOR_QUESTIONS_ENABLED", "false") or "false"
).lower() in ("1", "true", "yes", "on")
SCITEX_VISITOR_QUESTIONS_PER_ADDRESS = int(
    _getenv_alias("SCITEX_VISITOR_QUESTIONS_PER_ADDRESS", "3") or "3"
)
SCITEX_VISITOR_QUESTIONS_PER_DAY = int(
    _getenv_alias("SCITEX_VISITOR_QUESTIONS_PER_DAY", "200") or "200"
)

SCITEX_FUNDED_CHAT_ENABLED = (
    _getenv_alias("SCITEX_FUNDED_CHAT_ENABLED", "false") or "false"
).lower() in ("1", "true", "yes", "on")
SCITEX_FUNDED_CHAT_PROVIDER = _getenv_alias("SCITEX_FUNDED_CHAT_PROVIDER", "")
SCITEX_FUNDED_CHAT_MODEL = _getenv_alias("SCITEX_FUNDED_CHAT_MODEL", "")
SCITEX_FUNDED_CHAT_API_KEY = _getenv_alias("SCITEX_FUNDED_CHAT_API_KEY", "")
SCITEX_FUNDED_CHAT_GLOBAL_DAILY_CAP_USD = _getenv_alias(
    "SCITEX_FUNDED_CHAT_GLOBAL_DAILY_CAP_USD", "0"
)
SCITEX_FUNDED_CHAT_PROVIDER_DAILY_CAP_USD = _getenv_alias(
    "SCITEX_FUNDED_CHAT_PROVIDER_DAILY_CAP_USD", "0"
)
SCITEX_FUNDED_CHAT_MAX_REQUEST_COST_USD = _getenv_alias(
    "SCITEX_FUNDED_CHAT_MAX_REQUEST_COST_USD", "0"
)
SCITEX_FUNDED_CHAT_REQUESTS_PER_MINUTE = int(
    _getenv_alias("SCITEX_FUNDED_CHAT_REQUESTS_PER_MINUTE", "3") or "3"
)
SCITEX_FUNDED_CHAT_DAILY_LIMIT = int(
    _getenv_alias("SCITEX_FUNDED_CHAT_DAILY_LIMIT", "10") or "10"
)
SCITEX_FUNDED_CHAT_MAX_TOKENS = int(
    _getenv_alias(
        "SCITEX_FUNDED_CHAT_MAX_TOKENS", "2048"
    )  # pragma: allowlist secret -- output-token count, not a credential
    or "2048"
)
SCITEX_FUNDED_CHAT_TIMEOUT_SECONDS = int(
    _getenv_alias("SCITEX_FUNDED_CHAT_TIMEOUT_SECONDS", "30") or "30"
)
SCITEX_FUNDED_CHAT_RESERVATION_LEASE_SECONDS = int(
    _getenv_alias("SCITEX_FUNDED_CHAT_RESERVATION_LEASE_SECONDS", "120") or "120"
)
SCITEX_FUNDED_CHAT_MAX_REQUEST_BYTES = int(
    _getenv_alias("SCITEX_FUNDED_CHAT_MAX_REQUEST_BYTES", "65536") or "65536"
)
SCITEX_FUNDED_CHAT_MAX_MESSAGES = int(
    _getenv_alias("SCITEX_FUNDED_CHAT_MAX_MESSAGES", "64") or "64"
)
SCITEX_FUNDED_CHAT_MAX_MESSAGE_CHARS = int(
    _getenv_alias("SCITEX_FUNDED_CHAT_MAX_MESSAGE_CHARS", "32768") or "32768"
)


# Site guide: what GET /api/v1/hub/capabilities serves (the same rows feed the
# chat's "What can I do here?"). The budget is the most characters one answer
# holds when the request names none; a request may ask for less or more
# (?budget=). Every installed package is listed with one line; PACKAGES names
# the ones whose usage and full skill text (level 1 and 2) are served too
# (comma-separated skill names). Empty serves that text for none.
# DENIED_HOSTS replaces the host-name patterns (comma-separated regular
# expressions) of apps.infra.workspace_app.capability_guard; empty keeps its
# default list.
SCITEX_HUB_CAPABILITIES_BUDGET_CHARS = int(
    _getenv_alias("SCITEX_HUB_CAPABILITIES_BUDGET_CHARS", "24000") or "24000"
)
SCITEX_HUB_CAPABILITIES_PACKAGES = tuple(
    name.strip()
    for name in (_getenv_alias("SCITEX_HUB_CAPABILITIES_PACKAGES", "") or "").split(",")
    if name.strip()
)
SCITEX_HUB_CAPABILITIES_DENIED_HOSTS = tuple(
    name.strip()
    for name in (_getenv_alias("SCITEX_HUB_CAPABILITIES_DENIED_HOSTS", "") or "").split(
        ","
    )
    if name.strip()
)


# EOF
