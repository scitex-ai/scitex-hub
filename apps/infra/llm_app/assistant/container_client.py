"""The stdio MCP client the pane runs in the user's container, and its output.

:data:`CLIENT_SOURCE` runs inside the container as
``python -I -c CLIENT_SOURCE list`` or ``... call <tool> <json>``, followed by
``--timeout <seconds>`` and any number of ``--cd <dir>``. It starts
``scitex mcp start`` over stdio, changes first into the first ``--cd``
directory that exists (the project, as the container sees it) so the server
and every relative output path are in the project, and prints ONE line
starting with :data:`MARK` holding JSON: the tool list, or
``{"is_error", "content"}``. Everything else on stdout and stderr is noise
(the runner merges them), so only the marked line is read
(:func:`parse_output`).

The client bounds itself (``--timeout``): ``apptainer_runner`` checks its own
timeout only when a line of output arrives, so a silent process would
otherwise outlive it.
"""

from __future__ import annotations

import json

#: The prefix of the client's one result line.
MARK = "@@SCITEX_MCP_RESULT@@"
#: Seconds the client leaves itself below the runner's timeout to report.
CLIENT_MARGIN_SECONDS = 10

CLIENT_SOURCE = r"""
import asyncio, json, os, shutil, sys

MARK = "@@SCITEX_MCP_RESULT@@"


def emit(out):
    print(MARK + json.dumps(out, default=str), flush=True)


def server_command():
    beside = os.path.join(os.path.dirname(sys.executable), "scitex")
    if os.path.exists(beside):
        return beside
    return shutil.which("scitex") or "scitex"


async def session_run(op, name, args):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=server_command(), args=["mcp", "start"],
        env=dict(os.environ), cwd=os.getcwd(),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            if op == "list":
                tools = (await session.list_tools()).tools
                return [
                    {"name": t.name, "description": (t.description or "")[:300],
                     "schema": t.inputSchema}
                    for t in tools
                ]
            result = await session.call_tool(name, args)
            return {
                "is_error": bool(result.isError),
                "content": [
                    getattr(c, "text", None) or c.model_dump() for c in result.content
                ],
            }


def main(argv):
    op, rest = (argv[0] if argv else ""), argv[1:]
    name, args = "", {}
    if op == "call" and len(rest) >= 2:
        name, args, rest = rest[0], json.loads(rest[1]), rest[2:]
    elif op != "list":
        emit({"is_error": True, "content": ["usage: list | call <tool> <json>"]})
        return
    timeout, dirs = None, []
    while len(rest) >= 2:
        flag, value, rest = rest[0], rest[1], rest[2:]
        if flag == "--timeout":
            timeout = float(value)
        elif flag == "--cd":
            dirs.append(value)
    if dirs:
        here = next((d for d in dirs if os.path.isdir(d)), None)
        if here is None:
            emit({"is_error": True, "content": [
                "The project folder is not visible in the container (looked in "
                + ", ".join(dirs) + ")."]})
            return
        os.chdir(here)
    try:
        out = asyncio.run(asyncio.wait_for(session_run(op, name, args), timeout))
    except asyncio.TimeoutError:
        out = {"is_error": True, "content": [f"No answer within {timeout:.0f} s."]}
    except BaseException as exc:
        out = {"is_error": True, "content": [f"{type(exc).__name__}: {exc}"[:500]]}
    emit(out)


main(sys.argv[1:])
"""


def _client_timeout(timeout: int) -> str:
    return str(max(1, int(timeout) - CLIENT_MARGIN_SECONDS))


def list_command(timeout: int) -> list[str]:
    """The argv that lists the container's tools."""
    return [
        "python",
        "-I",
        "-c",
        CLIENT_SOURCE,
        "list",
        "--timeout",
        _client_timeout(timeout),
    ]


def call_command(
    name: str, arguments: dict, dirs: list[str], timeout: int
) -> list[str]:
    """The argv that calls one tool in the project (the first of *dirs* that exists)."""
    command = ["python", "-I", "-c", CLIENT_SOURCE, "call", name, json.dumps(arguments)]
    command += ["--timeout", _client_timeout(timeout)]
    for directory in dirs:
        command += ["--cd", directory]
    return command


def parse_output(result: dict) -> tuple[object, str]:
    """``(payload, "")`` from a runner result, else ``(None, error)``.

    Only the last line holding :data:`MARK` counts. Without one, the error
    names the exit code when it was not 0, and the end of the output.
    """
    stdout = str(result.get("stdout") or "")
    lines = [line for line in stdout.splitlines() if MARK in line]
    if not lines:
        code = result.get("returncode")
        tail = (stdout.strip() or str(result.get("stderr") or "").strip())[-300:]
        why = f"exited with code {code}" if code not in (0, None) else "gave no result"
        return None, f"The SciTeX tool {why}." + (f" {tail}" if tail else "")
    try:
        return json.loads(lines[-1].split(MARK, 1)[1]), ""
    except ValueError:
        return None, "The SciTeX tool's result could not be read."


def content_of(items) -> object:
    """A tool's content: JSON texts parsed, a single item unwrapped."""
    parsed = []
    for item in items if isinstance(items, list) else [items]:
        if isinstance(item, str):
            try:
                item = json.loads(item)
            except ValueError:
                pass
        parsed.append(item)
    return parsed[0] if len(parsed) == 1 else parsed


def first_text(items) -> str:
    """The first text of a tool's content (its error message)."""
    for item in items if isinstance(items, list) else [items]:
        if isinstance(item, str) and item.strip():
            return item.strip()[:500]
    return "The SciTeX tool reported an error."


# EOF
