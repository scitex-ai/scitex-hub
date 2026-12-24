"""AI programs in a person's home: nothing is downloaded that nobody asked for.

A home's ``bashrc`` used to install Node.js, Claude Code, Codex, Gemini and
``agents`` at the first login. ``SCITEX_HUB_TERMINAL_INSTALLS_AI_PROGRAMS`` (off
unless a deployment sets it) decides now. Off, a new ``bashrc`` holds no such
step, and in one written earlier the step's own condition is replaced by
``false``: one line changes, everything else in the file and in the home stays.
It is looked at each time the home is made ready, before a terminal starts.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from django.conf import settings

logger = logging.getLogger(__name__)

_IF_MISSING = (
    'if ! command -v claude &>/dev/null && ! [ -f "$HOME/.ai-cli-installed" ]; then'
)
_NEVER = "if false; then  # SciTeX installs no AI programs by itself any more"
#: The first line of the step, as every earlier version wrote it.
_STEP = re.compile(
    r"^if ! command -v claude\b[^\n]*\.ai-cli-installed[^\n]*;[ \t]*then[ \t]*$",
    re.MULTILINE,
)
_INSTALL = (
    r"""
# Auto-install AI CLI tools on first login (one-time setup)
"""
    + _IF_MISSING
    + r"""
    echo -e "\033[0;90m[SciTeX] Installing AI CLI tools (one-time setup)...\033[0m"
    if ! command -v node &>/dev/null; then
        curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | bash
        export NVM_DIR="$HOME/.nvm"
        [ -s "$NVM_DIR/nvm.sh" ] && . "$NVM_DIR/nvm.sh"
        nvm install 20 --lts 2>/dev/null
    fi
    if command -v npm &>/dev/null; then
        mkdir -p "$HOME/.npm-global"
        npm config set prefix "$HOME/.npm-global"
        npm install -g @anthropic-ai/claude-code @openai/codex @google/gemini-cli github:ywatanabe1989/agents 2>/dev/null
        touch "$HOME/.ai-cli-installed"
        echo -e "\033[0;90m[SciTeX] AI CLI tools installed: claude, codex, gemini, agents\033[0m"
    fi
fi
"""
)


def installs_by_itself() -> bool:
    return bool(getattr(settings, "SCITEX_HUB_TERMINAL_INSTALLS_AI_PROGRAMS", False))


def install_step() -> str:
    """The part of a new ``bashrc``; empty when nothing is installed unasked."""
    return _INSTALL if installs_by_itself() else ""


def follow_setting(bashrc: Path) -> bool:
    """Make a ``bashrc`` written earlier follow the setting; whether it changed."""
    if bashrc.is_symlink() or not bashrc.is_file():
        return False  # the person's own arrangement
    # As it is: a byte that is no UTF-8 is kept, and so are the line ends.
    with open(bashrc, encoding="utf-8", errors="surrogateescape", newline="") as file:
        before = file.read()
    if installs_by_itself():
        after = before.replace(_NEVER, _IF_MISSING)
    else:
        after = _STEP.sub(lambda _match: _NEVER, before)
    if after == before:
        return False
    with open(
        bashrc, "w", encoding="utf-8", errors="surrogateescape", newline=""
    ) as file:
        file.write(after)
    logger.info("The install step in %s follows the setting now", bashrc)
    return True


def welcome() -> bytes:
    """What a new terminal shows first; names no program that is not there."""
    if installs_by_itself():
        lines = (
            "1. Type claude, codex, or gemini and hit Enter",
            "2. Subscribe to and sign in to their services",
            "3. Ask agents anything about research, "
            "including SciTeX usage and app creation",
        )
    else:
        lines = (
            "1. Your projects are in ~/proj",
            "2. An AI program (claude, codex, gemini) that is not there: "
            "~/proj/dotfiles/README.md says how to install it",
        )
    text = "\r\n\x1b[1;36m  Welcome to SciTeX Hub\x1b[0m\r\n\r\n"
    text += "".join(f"\x1b[0;36m  {line}\x1b[0m\r\n" for line in lines)
    hide = "To hide this message: set SCITEX_HUB_SHOW_MOTD=false in config"
    return f"{text}\r\n\x1b[0;90m  {hide}\x1b[0m\r\n\r\n".encode()
