"""``/llms.txt``, ``/llms-full.txt`` and the MCP server card, derived.

An agent that knows only this host's address reads ``/llms.txt``
(https://llmstxt.org: an H1, a one-line blockquote summary, details, then
H2 sections of links) and learns how to authenticate, how writes and rate
limits behave, where the hosted MCP endpoint is, and every operation.

Nothing here restates an operation: each line is read from the same SDK
catalogue that serves ``/docs/api/catalog.json`` and the hosted MCP tool list
(``services.api_catalog.catalog()``), so a newly admitted operation appears
here without an edit. The prose rules (Bearer keys, ``Idempotency-Key``,
rate-limit headers, problem+json) are the API contract every operation
shares, and the header names come from the SDK where it defines them.
"""

from __future__ import annotations

TITLE = "SciTeX Cloud API"
SUMMARY = (
    "Research workflow platform for humans and AI agents: projects, files, "
    "statistics, figures, manuscripts and live papers through one versioned "
    "HTTP API, also served as MCP tools."
)


def _absolute(path: str) -> str:
    from apps.infra.public_app.services import api_catalog

    return api_catalog.base_url() + path


def _links() -> dict:
    from django.urls import reverse

    return {
        "api_keys": _absolute(reverse("accounts_app:api_keys")),
        "getting_started": _absolute(reverse("public_app:api_docs"))
        + "#getting-started",
        "reference": _absolute(reverse("public_app:api_index")),
        "catalog": _absolute(reverse("public_app:api_catalog_json")),
        "deprecations": _absolute(reverse("public_app:api_deprecations")),
        "llms_full": _absolute(reverse("public_app:llms_full_txt")),
        "mcp_card": _absolute(reverse("public_app:mcp_server_card")),
    }


def mcp_few_url() -> str:
    """The hosted MCP endpoint for AI assistants: few tools and a search."""
    from django.urls import reverse

    return _absolute(reverse("api-mcp-few"))


def mcp_url() -> str:
    """The hosted MCP endpoint with every tool (the SDK's route)."""
    from scitex_sdk.app.api_mcp_http import MCP_ROUTE

    return _absolute("/" + MCP_ROUTE)


def _cost() -> str:
    """What a call costs, in English whatever page asks; "" until it is approved."""
    from django.utils import translation

    from apps.infra.spend_app.credits import in_words

    with translation.override("en"):
        return in_words.calls_use_credit()


def _idempotency_header() -> str:
    from scitex_sdk.app.api_plugin import IDEMPOTENCY_KEY_HEADER

    return IDEMPOTENCY_KEY_HEADER


def _first_lines(base: str) -> list:
    """For an agent that has never heard of SciTeX: what it is, and what to read."""
    return [
        "SciTeX is open-source software for research, from data to a paper: literature, "
        "statistics, figures, the manuscript, and a record of where each number came "
        "from. It is a set of Python packages for your own computer, and SciTeX Hub, "
        "this website, where the same tools run in the browser and over an API.",
        "",
        "## Start here",
        "",
        "Everything in this section can be read without an account.",
        "",
        f"- [Start here]({base}/docs/start-here.md): what SciTeX is, what works "
        "without an account, which package for what",
        f"- [Documentation]({base}/docs/index.md): every page as plain text",
        f"- [Skills]({base}/docs/skills/index.md): how to use each package, written "
        "for AI agents. Put `.md` in place of the last slash of any skill page to "
        "read it as text",
        f"- [All skills in one file]({base}/docs/skills/all.zip): each folder is one "
        "skill, SKILL.md is its first page",
        "",
    ]


def _preamble(catalog: dict, links: dict) -> list:
    idem = _idempotency_header()
    cost = _cost()
    return [
        "# SciTeX",
        "",
        f"> {SUMMARY}",
        "",
        *_first_lines(catalog['base_url']),
        "## Web API",
        "",
        f"Base URL: {catalog['base_url']}/api/v1 (JSON over HTTPS).",
        "",
        "Scripts and AI agents are welcome users of this API"
        + (". " if cost else "; the only limits are the rate limits below. ")
        + "Every operation listed here is one this host has admitted and serves.",
        "",
        "- Auth: send `Authorization: Bearer <key>`. Create a key (shown once, "
        f"starts with `scitex_`) at {links['api_keys']}. Scopes are "
        "`<package>:<resource>:<read|write>`; a key reaches only the "
        "operations its scopes name (403 `insufficient_scope` otherwise).",
        "  Withdraw a key on the same page: Delete ends it at once, Deactivate "
        "pauses it (401 `api.key_paused`).",
        f"- Writes: an operation that changes something needs an `{idem}` header "
        f"(any unique string, e.g. a UUID); its line below says so (needs `{idem}`). "
        "A POST that only computes an answer, such as a figure or a statistical "
        "test, needs none. Retrying with the same key and body "
        "replays the first answer with `Idempotent-Replayed: true` and no second "
        "effect; the same key with a different body answers 409.",
        "- Responses: a success wraps the resource in `data`. Errors are RFC 9457 "
        "`application/problem+json` with `code`, `request_id` and `retryable`.",
        "- Whose fault: every error has `fault`. `caller`: change the request. "
        "`server`: it failed on our side (a service is off, a worker is gone); "
        "that is never charged, and `message` is a sentence to pass on to the "
        "person. `charged` says for every error whether it cost something, "
        "`charged_usd` how much. `retryable` says "
        "whether the same call may work later; `Retry-After` is sent only when "
        "the time is known. MCP tools answer the same fields with `isError: "
        "true`, and a job that failed has them in its `error`.",
        *([f"- Cost: {cost} `hub.credits.get` says what is left."] if cost else []),
        "- Files: a `file_id` is the file's path with `~` for `/` "
        "(`data/raw.csv` is `data~raw.csv`). `hub.files.get` answers the text "
        "of a small text file in `content` and any file's bytes at "
        "`download_url`. To send a file: `hub.uploads.create`, then `PUT` its "
        "bytes to the `upload_url` you get (no key needed there).",
        "- Language: texts for people come in the language of `Accept-Language` "
        "(`en`, `ja`), in English without it.",
        "- A new project starts with folders and an example; send `template: "
        "blank` to `hub.projects.create` for an empty one.",
        "- Lists: cursor-paginated; pass `limit` (at most 200) and the `cursor` "
        "the previous page returned.",
        "- Rate limits: responses carry `RateLimit-Policy` and `RateLimit` "
        "headers; over the limit the answer is 429 with `Retry-After` "
        "(seconds to wait).",
        f"- MCP: {mcp_few_url()} (Streamable HTTP, JSON-RPC) with the same Bearer "
        "key. It lists a few tools; `find_tools` finds the others by what you want "
        "to do, `use_reading_tool` and `use_tool` run them. Every tool in one long "
        f"list: {mcp_url()}. Any ordinary API key works; its scopes decide which "
        "tools there are. Server card: " + links["mcp_card"],
        "- Clients: `pip install scitex-sdk`, then in Python "
        "`from scitex_sdk.app.api_client import ApiClient; "
        'ApiClient().call("<operation_id>", ...)` (key from `$SCITEX_API_KEY`; '
        "writes get an idempotency key automatically), or on the command line "
        "`scitex-sdk api call <operation_id> -p name=value`.",
        "",
        *_grammar_lines(catalog.get("grammar")),
        *_word_lines(catalog.get("fact_words")),
        "## Docs",
        "",
        f"- [Getting started]({links['getting_started']}): create a key, "
        "first call, first write, MCP",
        f"- [Operation catalogue (JSON)]({links['catalog']}): every operation "
        "with method, path, scope, parameters and examples",
        f"- [API reference]({links['reference']}): the same, as pages",
        f"- [Deprecated routes]({links['deprecations']}): legacy routes and "
        "their v1 successors",
        f"- [Full text]({links['llms_full']}): this file plus every "
        "operation's parameters and examples",
        "",
    ]


#: Prose keys of the catalogue's ``grammar`` section, in reading order.
_GRAMMAR_PROSE = (
    ("package", "Package"),
    ("resource", "Resource"),
    ("action", "Action"),
    ("case", "Case"),
    ("operation_id", "Operation id"),
    ("scope", "Scope"),
    ("mcp_tool", "MCP tool"),
)


def _code_list(values) -> str:
    return ", ".join(f"`{v}`" for v in values)


def _grammar_lines(grammar) -> list:
    """``## URL grammar`` from the catalogue's ``grammar`` section (SDK).

    Rendered, never written here: every rule comes from the catalogue, so
    the text follows the SDK's rules. Empty when the section is absent.
    """
    if not grammar:
        return []
    lines = ["## URL grammar", ""]
    if grammar.get("url"):
        lines.append(f"- URL: `{grammar['url']}`")
    for key, label in _GRAMMAR_PROSE:
        if grammar.get(key):
            lines.append(f"- {label}: {grammar[key]}")
    if grammar.get("packages"):
        lines.append(f"- Packages: {_code_list(grammar['packages'])}")
    verbs = grammar.get("verbs") or {}
    if verbs:
        lines.append(
            "- Verbs: "
            + "; ".join(f"`{verb}` = `{rule}`" for verb, rule in verbs.items())
        )
    if grammar.get("actions_in_use"):
        lines.append(f"- Actions in use: {_code_list(grammar['actions_in_use'])}")
    fields = grammar.get("fields") or {}
    if fields:
        lines.append(
            "- Shared fields: "
            + "; ".join(f"`{name}`: {rule}" for name, rule in fields.items())
        )
    return lines + [""]


def _word_lines(words) -> list:
    """``## Words``: what the facts behind each operation mean."""
    if not words:
        return []
    return [
        "## Words",
        "",
        "Each operation below ends with what it needs and makes, in these words:",
        "",
        *(f"- `{word}`: {meaning}" for word, meaning in words.items()),
        "",
        "`changes`: whom a change reaches (nothing is said where it changes "
        "nothing). `compute`: metered compute. `money`: a price per call.",
        "",
    ]


def _facts(entry: dict) -> str:
    """The facts of one operation in a few words, "" when there are none."""
    facts = entry.get("facts") or {}
    said = [
        f"{key} {', '.join(facts[key])}" for key in ("needs", "makes") if facts.get(key)
    ]
    if facts.get("changes", "nothing") != "nothing":
        final = "" if facts.get("undo") else ", cannot be undone"
        said.append(f"changes {facts['changes']}{final}")
    if facts.get("cost", "free") != "free":
        said.append(facts["cost"])
    return "; ".join(said)


def _access(entry: dict) -> str:
    auth = entry["auth"]
    if auth["public"]:
        return "public, no key needed"
    text = f"scope `{auth['scope']}`"
    if auth["idempotency_key"]:
        text += f", needs `{_idempotency_header()}`"
    return text


def _operation_line(entry: dict) -> str:
    target = _absolute(entry["docs_path"]) if entry.get("docs_path") else ""
    label = f"{entry['method']} {entry['path']}"
    head = f"[{label}]({target})" if target else label
    line = f"- {head}: {entry['summary']} ({_access(entry)}; `{entry['operation_id']}`)"
    facts = _facts(entry)
    return f"{line} [{facts}]" if facts else line


def _package_heading(section: dict) -> str:
    return f"## {section['title']} (`{section['base_path']}`)"


def llms_txt() -> str:
    """The short index: rules, docs, then one line per operation."""
    from apps.infra.public_app.services import api_catalog

    catalog = api_catalog.catalog()
    lines = _preamble(catalog, _links())
    for section in catalog["packages"]:
        lines += [_package_heading(section), ""]
        lines += [_operation_line(e) for e in section["operations"]]
        lines.append("")
    return "\n".join(lines)


def _param_line(param: dict) -> str:
    need = "required" if param["required"] else "optional"
    text = f"  - `{param['name']}` ({param['in']}, {param['type']}, {need})"
    if param.get("description"):
        text += f": {param['description']}"
    if param.get("enum"):
        text += " One of: " + ", ".join(f"`{v}`" for v in param["enum"]) + "."
    return text


def _operation_block(entry: dict, languages: dict) -> list:
    lines = [f"### {entry['operation_id']}", "", _operation_line(entry)]
    if entry["params"]:
        lines += ["- Parameters:"] + [_param_line(p) for p in entry["params"]]
    if entry.get("mcp_tool"):
        lines.append(f"- MCP tool: `{entry['mcp_tool']}`")
    for interface, example in entry["examples"].items():
        lines += ["", f"```{languages.get(interface, '')}", example, "```"]
    return lines + [""]


def llms_full_txt() -> str:
    """The index plus every operation's parameters and examples."""
    from apps.infra.public_app.services import api_catalog

    catalog = api_catalog.catalog()
    languages = catalog.get("example_languages", {})
    lines = _preamble(catalog, _links())
    for section in catalog["packages"]:
        lines += [_package_heading(section), ""]
        for entry in section["operations"]:
            lines += _operation_block(entry, languages)
    return "\n".join(lines)


def mcp_server_card() -> dict:
    """``/.well-known/mcp.json``: where the hosted MCP server is and how to
    authenticate, for clients that discover servers by host name."""
    links = _links()
    card = {
        "name": "scitex",
        "title": TITLE,
        "description": SUMMARY,
        "endpoint": mcp_few_url(),
        "endpoint_with_every_tool": mcp_url(),
        # Asks for a sign-in instead of a key (OAuth 2.1, RFC 9728).
        "endpoint_with_sign_in": mcp_few_url() + "/auth",
        "transport": "streamable-http",
        "auth": {
            "scheme": "bearer",
            "header": "Authorization",
            "obtain_key": links["api_keys"],
            "note": (
                "Any ordinary API key works; its scopes decide which tools "
                "tools/list shows."
            ),
        },
        "documentation": links["getting_started"],
        "llms_txt": _absolute("/llms.txt"),
        "catalog": links["catalog"],
    }
    endpoint = _hosted_endpoint()
    if endpoint is not None:
        card["name"] = endpoint.server_name
        card["version"] = endpoint.server_version
    return card


def _hosted_endpoint():
    """The hosted MCP endpoint this Hub mounted, for its own name/version."""
    from config import urls

    return getattr(urls, "_mcp_endpoint", None)


# EOF
