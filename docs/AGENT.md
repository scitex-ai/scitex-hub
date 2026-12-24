# Agent Integration

> AI coding agents (Claude, Codex, Gemini) work inside SciTeX terminals with shared MCP tools.

## Supported Agents

| Agent | Package | Command |
|-------|---------|---------|
| Claude Code | `@anthropic-ai/claude-code` | `claude` |
| OpenAI Codex | `@openai/codex` | `codex` |
| Google Gemini | `@google/gemini-cli` | `gemini` |

None of them is installed for you. Install the one you want in your terminal:
`npm install -g @anthropic-ai/claude-code`, after `nvm install --lts` where Node.js
is missing. (A Hub of your own can bring back the installation at the first login
with `SCITEX_HUB_TERMINAL_INSTALLS_AI_PROGRAMS=true`.)

## Agent Sources

What you install with `npm install -g` lies in your home:

```
~/.nvm/           # Node Version Manager (v0.40.1)
~/.npm-global/    # npm global prefix
  bin/
    claude        # @anthropic-ai/claude-code
    codex         # @openai/codex
    gemini        # @google/gemini-cli
    agents        # agents CLI (ywatanabe1989/agents fork)
```

## Agent Configs

### The `agents` Package

The [agents CLI](https://github.com/ywatanabe1989/agents) (fork of [amtiYo/agents](https://github.com/amtiYo/agents)) synchronizes
MCP server configuration across all AI coding tools from a single source of truth:

```
<project>/
  .agents/
    agents.json    # Single source of truth (schema v3)
    local.json     # Secrets (gitignored)
    skills/        # Synced to .claude/skills/, .cursor/skills/, etc.
    commands/      # Synced to .claude/commands/ (Claude Code only)
    hooks/         # Synced to .claude/hooks/ (Claude Code only)
  AGENTS.md        # Unified instructions for all AI tools
  .mcp.json        # Claude Code MCP server (direct fallback)
```

### agents.json

Auto-generated on terminal connect (`ensure_agents_config()`):

```json
{
  "schemaVersion": 3,
  "instructions": {"path": "AGENTS.md"},
  "integrations": {
    "enabled": ["claude", "codex", "gemini", "cursor", "copilot_vscode"]
  },
  "mcp": {
    "servers": {
      "scitex": {
        "label": "SciTeX Platform",
        "description": "145+ MCP tools for plotting, statistics, literature, writing",
        "transport": "stdio",
        "command": "/usr/local/bin/scitex",
        "args": ["mcp", "start"],
        "env": {
          "SCITEX_MCP_USE_PLT": "1",
          "SCITEX_MCP_USE_STATS": "1",
          "SCITEX_MCP_USE_SCHOLAR": "1",
          "..."
        }
      }
    }
  }
}
```

### Synchronization

On every login, `.bashrc` runs:

```bash
if command -v agents &>/dev/null && [ -d ".agents" ]; then
    agents sync --quiet 2>/dev/null
fi
```

This propagates `agents.json` to each tool's native config format:
- Claude Code: `.mcp.json`
- Codex: its own config
- Gemini: its own config
- Skills: `.claude/skills/`, `.cursor/skills/`, `.gemini/skills/`, `.windsurf/skills/`
- Commands: `.claude/commands/` (Claude Code only)
- Hooks: `.claude/hooks/` (Claude Code only)

### MCP Tool Groups

All groups are enabled by default:

| Group | Tools |
|-------|-------|
| PLT | Plotting (line, scatter, bar, heatmap, ...) |
| STATS | Statistical tests (t-test, ANOVA, ...) |
| SCHOLAR | Literature search, PDF download, BibTeX |
| WRITER | LaTeX manuscript compilation |
| CLEW | Workflow pipeline management |
| AUDIO | Text-to-speech |
| DIAGRAM | Mermaid, Graphviz diagrams |
| CAPTURE | Screenshots |
| INTROSPECT | API inspection (signature, source, docstring) |
| TEMPLATE | Project templates |
| PROJECT | File I/O within project |
| DATASET | OpenNeuro, DANDI, PhysioNet |
| DEV | Development tools (versions, testing) |
| LINTER | Code quality checks |
| SOCIAL | Social media posting |
| UI | Browser notifications |
| USAGE | Usage tracking |

### Source Code

| File | Purpose |
|------|---------|
| `apps/console_app/services/agents_config.py` | Config generation + `ensure_agents_config()` |
| `apps/console_app/views/terminal/dotfiles.py` | bashrc template with auto-install + sync |
| `apps/console_app/views/terminal/workspace.py` | Workspace setup calling agents config |
