"""The AI destinations a user may pick in the assistant pane.

The list is configuration, never code (operator, 2026-12-16: "switch the model
at any time, e.g. Qwen on TSUBAME in prod, Groq on dev"):

* the SDK's configured destination (``SCITEX_APP_LLM_PROVIDER`` / ``_MODEL`` /
  ``_API_BASE`` / ``_API_KEY``) comes first when it is set, as before;
* ``SCITEX_HUB_ASSISTANT_DESTINATIONS`` adds more, as a JSON list::

    [{"label": "Qwen · TSUBAME", "provider": "TSUBAME", "model": "qwen3",
      "api_base": "https://.../v1", "api_key_env": "SCITEX_HUB_TSUBAME_API_KEY",
      "tools": true}]

A key is never written into that list: ``api_key_env`` names the environment
variable that holds it, and only ``SCITEX_*API_KEY`` names are read, so the
list cannot point at another secret of the process. ``api_key_file`` instead
names a file inside ``SCITEX_HUB_ASSISTANT_KEY_DIR`` (default
``/run/secrets``), read when a request is sent (a key mounted read-only).

``staff_only: true`` shows an entry only to staff, plus the usernames in its
``users`` list (test accounts): for endpoints whose terms forbid third-party
use (TSUBAME). Every other user neither sees nor can name it. ``tools`` says the
endpoint accepts OpenAI-style tool calls; only then does the assistant get app
actions. An entry that does not validate is left out and logged, never sent to.

A turn goes to the entry the user chose, or to none (operator, 2026-12-22:
"Making it a fallback is not OK; switching by hand is fine"). The old
``fallback`` key is ignored and logged once; ``wait_through_gap_seconds``
(old name ``fallback_after_seconds``) only waits out a short gap of the same
entry (``assistant.serving``).

``clearance`` is the highest material grade the entry may receive
(a step from 1 to 8, or the id of a level, ``project_app.services.grades``:
``public`` < ``internal`` < ``confidential`` unless the host names its own; a
step between two levels counts as the lower one; the default destination's
comes from ``SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE``). One that names none
gets the lowest level only, and is logged once (operator, 2026-12-23, uid
3730): a file without a mark is above it, so forgetting either lets nothing
out. Give an endpoint inside the deployment the highest level, and a public
external API the lowest when only that may leave.

``max_tools`` and ``tool_tokens`` bound the tool definitions one request
carries (their count, their estimated tokens); without them a known
``context_tokens`` gives a quarter of it, else the deployment's defaults
(``SCITEX_HUB_ASSISTANT_MAX_TOOLS`` / ``_TOOL_TOKENS``), sized for a
per-minute token limit. Which tools fill it: ``assistant.tool_budget``.

``self_hosted: true`` says that the model is our own and nobody pays per token:
its replies may be longer. ``reply_tokens`` sets one entry's own limit; on a
paid model it raises what an answer may cost (``assistant.reply_limit``).
``thinking_tokens`` ends the thinking of a model on a vLLM server there, so that
it cannot use up the whole reply (sent as ``thinking_token_budget``). It turns
open failures into wrong answers: measured in docs/development/assistant-actions.md.

Every entry is still disclosed before a prompt is sent: the browser names the
destination it was shown (its ``id``), and a request naming an id that is not
in this list is refused, exactly as for the single destination before.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from django.conf import settings
from scitex_sdk.app import chat as sdk_chat

from apps.infra.project_app.services import grades

logger = logging.getLogger(__name__)

_KEY_ENV = re.compile(r"^SCITEX_[A-Z0-9_]*API_KEY$")
_MAX_LABEL = 60
DEFAULT_KEY_ENV = "SCITEX_APP_LLM_API_KEY"
#: Tool definitions per request when neither the entry nor the settings say:
#: the most an OpenAI-compatible API accepts (Groq: 128) ...
DEFAULT_MAX_TOOLS = 128
#: ... and their estimated tokens (``chat_prompt.estimate_tokens``, a byte in
#: three: tool JSON counts about 2.7 times its provider tokens, dev
#: 2026-12-22: 128 tools, about 195 KB, were 24230 prompt tokens on Groq).
#: 6000 is about 2300 provider tokens, what is left of an 8000 tokens-per-
#: minute limit (Groq on_demand) after the system text, the history and a
#: 2048-token reply; it holds the page's own actions (about 3700) and a few
#: container tools.
DEFAULT_TOOL_TOKENS = 6000


def _positive_setting(name: str, default: int) -> int:
    try:
        value = int(getattr(settings, name, default))
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


@dataclass(frozen=True)
class AssistantDestination:
    """One AI destination of the pane; holds the name of its key, not the key."""

    label: str
    destination: sdk_chat.ChatDestination
    api_key_env: str = ""
    tools: bool = False
    api_key_file: str = ""
    staff_only: bool = False
    users: tuple = ()
    #: Usernames for whom this entry is the default (listed first).
    default_for: tuple = ()
    #: Tokens of conversation history this destination is sent (0: derived
    #: from ``context_tokens``, else SCITEX_HUB_ASSISTANT_HISTORY_TOKENS).
    history_tokens: int = 0
    #: The model's context size in tokens (0: unknown).
    context_tokens: int = 0
    #: The model's context size when it is only to be SHOWN (0: not set): a
    #: provider with a small per-minute limit (Groq) must keep the small
    #: budgets that ``context_tokens`` would enlarge.
    shown_context_tokens: int = 0
    #: Seconds a down endpoint is waited for, on this same model ("switching"
    #: line), before the turn is refused (``assistant.serving``); 0 refuses at
    #: once. ``fallback_after_seconds`` is the old name of the key.
    wait_through_gap_seconds: int = 0
    #: The highest material grade this destination may receive
    #: (``project_app.services.grades``).
    clearance: str = field(default_factory=grades.lowest)
    #: Characters of one tool result this destination reads (0: derived from
    #: ``context_tokens``, else SCITEX_HUB_ASSISTANT_RESULT_CHARS).
    result_chars: int = 0
    #: The most tool definitions one request carries, and their estimated
    #: tokens (0: derived, :meth:`tool_budget`).
    max_tools: int = 0
    tool_tokens: int = 0
    #: A model of our own: nobody pays per token (``assistant.reply_limit``).
    self_hosted: bool = False
    #: Output tokens of one reply, thinking included (0: ``reply_limit``'s).
    reply_tokens: int = 0
    #: Of these, the most for thinking (0: nothing is sent).
    thinking_tokens: int = 0

    @property
    def id(self) -> str:
        return self.destination.id

    @property
    def provider(self) -> str:
        return self.destination.provider

    @property
    def model(self) -> str:
        return self.destination.model

    @property
    def api_base(self) -> str:
        return self.destination.api_base

    def api_key(self) -> str:
        if self.api_key_file:
            try:
                return Path(self.api_key_file).read_text(encoding="utf-8").strip()
            except OSError:
                logger.warning("assistant destination key file is not readable")
                return ""
        return os.getenv(self.api_key_env, "") if self.api_key_env else ""

    def history_budget(self) -> int:
        """Tokens of history to send: the entry's own budget, else its context
        size less room for the system text, tools and the reply, else the
        deployment default (small enough for a per-minute token limit)."""
        if self.history_tokens > 0:
            return self.history_tokens
        if self.context_tokens > 0:
            reserve = int(
                getattr(settings, "SCITEX_HUB_ASSISTANT_CONTEXT_RESERVE_TOKENS", 32768)
            )
            return max(0, self.context_tokens - reserve)
        return int(getattr(settings, "SCITEX_HUB_ASSISTANT_HISTORY_TOKENS", 3000))

    def result_budget(self) -> int | None:
        """Characters of one tool result: the entry's own, else a share of a
        known context (a large model reads a whole series), else ``None``
        (the deployment default, small for a per-minute token limit)."""
        if self.result_chars > 0:
            return self.result_chars
        if self.context_tokens > 0:
            return max(2400, min(32000, self.context_tokens // 4))
        return None

    def tool_budget(self) -> tuple[int, int]:
        """``(max tools, tool-definition tokens)`` one request may carry.

        The entry's own ``max_tools`` / ``tool_tokens``; else, for a known
        context, a quarter of it for the definitions; else the deployment
        defaults (SCITEX_HUB_ASSISTANT_MAX_TOOLS / _TOOL_TOKENS), sized for a
        provider's per-minute token limit (dev, 2026-12-22: 228 tools were
        refused for their count, 128 for 26278 tokens over a limit of 8000).
        """
        default_count = _positive_setting(
            "SCITEX_HUB_ASSISTANT_MAX_TOOLS", DEFAULT_MAX_TOOLS
        )
        if self.tool_tokens > 0:
            tokens = self.tool_tokens
        elif self.context_tokens > 0:
            tokens = self.context_tokens // 4
        else:
            tokens = _positive_setting(
                "SCITEX_HUB_ASSISTANT_TOOL_TOKENS", DEFAULT_TOOL_TOKENS
            )
        return (self.max_tools or default_count), tokens

    def context_window(self) -> int:
        """The model's context size to show the user (0: unknown)."""
        return self.context_tokens or self.shown_context_tokens

    def visible_to(self, user) -> bool:
        """Unrestricted entries for everyone; staff-only ones for staff and ``users``."""
        if not self.staff_only:
            return True
        if not getattr(user, "is_authenticated", False):
            return False
        return bool(
            getattr(user, "is_staff", False)
            or getattr(user, "is_superuser", False)
            or getattr(user, "username", None) in self.users
        )

    def as_dict(self) -> dict:
        """The public wire form: what the user is shown before sending.

        ``context_tokens`` only when a size is configured: the pane never
        shows a guessed limit."""
        window = self.context_window()
        return {
            **({"context_tokens": window} if window > 0 else {}),
            **self.destination.as_dict(),
            "label": self.label,
            "tools": self.tools,
            "clearance": self.clearance,
        }


def _label(value, provider: str, model: str) -> str:
    text = " ".join(str(value or "").split())[:_MAX_LABEL]
    return text or f"{provider} · {model}"


def configured_default() -> AssistantDestination | None:
    """The deployment's default destination (``SCITEX_APP_LLM_*``), if any."""
    try:
        destination = sdk_chat.configured_destination()
    except ValueError:
        return None
    return AssistantDestination(
        label=_label(
            getattr(settings, "SCITEX_HUB_ASSISTANT_DEFAULT_LABEL", ""),
            destination.provider,
            destination.model,
        ),
        destination=destination,
        api_key_env=DEFAULT_KEY_ENV,
        tools=bool(getattr(settings, "SCITEX_HUB_ASSISTANT_DEFAULT_TOOLS", False)),
        clearance=_default_clearance(),
        self_hosted=bool(
            getattr(settings, "SCITEX_HUB_ASSISTANT_DEFAULT_SELF_HOSTED", False)
        ),
    )


def _default_clearance() -> str:
    """SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE; the lowest (strictest) if invalid."""
    try:
        return _clearance(
            getattr(settings, "SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE", None),
            "the default destination (SCITEX_HUB_ASSISTANT_DEFAULT_CLEARANCE)",
        )
    except ValueError as exc:
        logger.error(
            "default destination: %s; treating it as '%s'", exc, grades.lowest()
        )
        return grades.lowest()


#: Destinations already logged for naming no clearance.
_WARNED_NO_CLEARANCE: set = set()


def _clearance(value, label: str) -> str:
    """The id of a destination's clearance; the lowest level when unset.

    *value* is a level's id, or a step from 1 to 8 (``5`` or ``"5"``): then the
    highest level of this host that is not above it. Every host has a level at
    step 1 (``use_levels`` insists), so a step never opens more than it says.
    """
    if value in (None, ""):
        if label not in _WARNED_NO_CLEARANCE:
            _WARNED_NO_CLEARANCE.add(label)
            logger.warning(
                "assistant: %s names no clearance; it gets %s material only",
                label,
                grades.lowest(),
            )
        return grades.lowest()
    if isinstance(value, str) and re.fullmatch("[1-8]", value):
        value = int(value)
    if type(value) is int:  # not True
        return grades.level_at(value)
    if value not in grades.ids():
        raise ValueError(
            f"clearance must be one of {', '.join(grades.ids())}, or a step from 1 to 8"
        )
    return value


def _key_file(value) -> str:
    """The key file's path when it lies inside the configured key directory."""
    if not value:
        return ""
    base = Path(getattr(settings, "SCITEX_HUB_ASSISTANT_KEY_DIR", "/run/secrets"))
    path = Path(str(value))
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("api_key_file must be an absolute path")
    if base.resolve() not in path.resolve().parents:
        raise ValueError("api_key_file must lie in SCITEX_HUB_ASSISTANT_KEY_DIR")
    return str(path)


def _entry(raw) -> AssistantDestination:
    if not isinstance(raw, dict):
        raise ValueError("entry is not an object")
    key_env = str(raw.get("api_key_env") or "")
    if key_env and not _KEY_ENV.match(key_env):
        raise ValueError("api_key_env must name a SCITEX_*API_KEY variable")
    key_file = _key_file(raw.get("api_key_file"))
    users = raw.get("users") or ()
    if not isinstance(users, (list, tuple)):
        raise ValueError("users must be a list of usernames")
    default_for = raw.get("default_for") or ()
    if not isinstance(default_for, (list, tuple)):
        raise ValueError("default_for must be a list of usernames")
    destination = sdk_chat.ChatDestination(
        str(raw.get("provider") or "").strip(),
        str(raw.get("model") or "").strip(),
        str(raw.get("api_base") or "").strip().rstrip("/"),
    )
    label = _label(raw.get("label"), destination.provider, destination.model)
    _warn_fallback(raw, label)
    return AssistantDestination(
        label=label,
        destination=destination,
        api_key_env=key_env,
        tools=raw.get("tools") is True,
        api_key_file=key_file,
        staff_only=raw.get("staff_only") is True,
        users=tuple(str(name) for name in users),
        default_for=tuple(str(name) for name in default_for),
        clearance=_clearance(raw.get("clearance"), label),
        history_tokens=_tokens(raw, "history_tokens"),
        context_tokens=_tokens(raw, "context_tokens"),
        shown_context_tokens=_tokens(raw, "shown_context_tokens"),
        result_chars=_tokens(raw, "result_chars"),
        self_hosted=raw.get("self_hosted") is True,
        reply_tokens=_tokens(raw, "reply_tokens"),
        thinking_tokens=_tokens(raw, "thinking_tokens"),
        # The tool budget (``tool_budget``): count, then definition tokens.
        **{key: _tokens(raw, key) for key in ("max_tools", "tool_tokens")},
        wait_through_gap_seconds=_gap_seconds(raw),
    )


#: Labels of entries already warned about their ``fallback`` key.
_WARNED_FALLBACK: set = set()


def _warn_fallback(raw: dict, label: str) -> None:
    """Log once per entry that its ``fallback`` key is ignored now.

    Operator, 2026-12-22: a turn never moves to another model by itself; the
    user switches models by hand in the pane.
    """
    if "fallback" not in raw or label in _WARNED_FALLBACK:
        return
    _WARNED_FALLBACK.add(label)
    logger.warning(
        "assistant destination %s: fallback is no longer supported; "
        "switch models by hand in the pane",
        label,
    )


def _gap_seconds(raw: dict) -> int:
    """``wait_through_gap_seconds``, else its old name ``fallback_after_seconds``."""
    if "wait_through_gap_seconds" in raw:
        return _tokens(raw, "wait_through_gap_seconds")
    return _tokens(raw, "fallback_after_seconds")


def _tokens(raw: dict, name: str) -> int:
    value = raw.get(name)
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _configured_extra() -> list:
    raw = getattr(settings, "SCITEX_HUB_ASSISTANT_DESTINATIONS", ())
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "[]")
        except ValueError:
            logger.warning("SCITEX_HUB_ASSISTANT_DESTINATIONS is not JSON; ignored")
            return []
    return list(raw) if isinstance(raw, (list, tuple)) else []


def catalog(user=None) -> list[AssistantDestination]:
    """Every destination *user* may use, the default first; duplicates once.

    Without a user only unrestricted entries are listed.
    """
    entries = []
    default = configured_default()
    if default is not None:
        entries.append(default)
    for position, raw in enumerate(_configured_extra()):
        try:
            entries.append(_entry(raw))
        except ValueError as exc:
            logger.warning("assistant destination %d left out: %s", position, exc)
    unique = {}
    for entry in entries:
        if entry.visible_to(user):
            unique.setdefault(entry.id, entry)
    listed = list(unique.values())
    # An entry named as this user's default (``default_for``) comes first.
    name = getattr(user, "username", None)
    own = [e for e in listed if name and name in e.default_for]
    return own[:1] + [e for e in listed if e not in own[:1]]


def managed_for(user=None) -> bool:
    """Whether *user* asks the deployment's destinations, not with an own key.

    With ``SCITEX_HUB_ASSISTANT_OWN_KEYS_ELSE`` only those for whom one is listed.
    """
    if not settings.SCITEX_HUB_MANAGED_ASSISTANT_ENABLED:
        return False
    return not settings.SCITEX_HUB_ASSISTANT_OWN_KEYS_ELSE or bool(catalog(user))


def resolve(destination_id: object, user=None) -> AssistantDestination | None:
    """The destination listed for *user* that the browser named, or ``None``."""
    for entry in catalog(user):
        if entry.destination.matches(destination_id):
            return entry
    return None


# EOF
