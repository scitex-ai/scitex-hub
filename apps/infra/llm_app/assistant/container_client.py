"""The MCP client the pane runs in the user's container, and its output.

:data:`CLIENT_SOURCE` runs inside the container as
``python -I -c CLIENT_SOURCE list`` or ``... call <tool> <json>``, followed by
``--timeout <seconds>`` and any number of ``--cd <dir>``. It changes first
into the first ``--cd`` directory that exists (the project, as the container
sees it) so every relative output path is in the project, and prints ONE line
starting with :data:`MARK` holding JSON: the tool list, or
``{"is_error", "content"}``. Everything else on stdout and stderr is noise
(the runner merges them), so only the marked line is read
(:func:`parse_output`).

**In process first.** The client builds the SciTeX umbrella server in its own
interpreter (``scitex._mcp.get_server``, scitex >= 2.30.9) and talks to it
through ``fastmcp.Client(server)``, the in-memory transport. A ``call``
mounts only the peers whose namespace prefixes the tool's name
(``SCITEX_MCP_USE_<NS>=0`` for the others, set before the build). Measured
2026-12-22 for ``figrecipe_plt_plot`` at load ~25 (medians of 3): 6.2 s over
stdio, 2.7 s with this client; ``list`` 5.6 s and 4.3 s, the same 745 tools.
When that scitex has no builder, or the narrowed
server lacks the tool, the client falls back to ``scitex mcp start`` over
stdio with the environment it was given.

The client bounds itself (``--timeout``): ``apptainer_runner`` checks its own
timeout only when a line of output arrives, so a silent process would
otherwise outlive it. It ends with ``os._exit`` so a thread left behind (a
peer's wedged import, a tool's worker) cannot hold the exit.
"""

from __future__ import annotations

import json
import re

#: The prefix of the client's one result line.
MARK = "@@SCITEX_MCP_RESULT@@"
#: Seconds the client leaves itself below the runner's timeout to report.
CLIENT_MARGIN_SECONDS = 10

CLIENT_SOURCE = r"""
import os, sys

# -I ignores PYTHONPYCACHEPREFIX; without it the .pyc files fill the
# instance's small tmpfs. Subprocesses inherit the variable itself.
sys.pycache_prefix = os.environ.get("PYTHONPYCACHEPREFIX") or None

import asyncio, json, shutil, threading, time

MARK = "@@SCITEX_MCP_RESULT@@"


def emit(out):
    print(MARK + json.dumps(out, default=str), flush=True)


def server_command():
    beside = os.path.join(os.path.dirname(sys.executable), "scitex")
    if os.path.exists(beside):
        return beside
    return shutil.which("scitex") or "scitex"


def listed(tools):
    return [
        {"name": t.name, "description": (t.description or "")[:300],
         "schema": t.inputSchema}
        for t in tools
    ]


def called(result):
    return {
        "is_error": bool(result.isError),
        "content": [
            getattr(c, "text", None) or c.model_dump() for c in result.content
        ],
    }


def narrow(umbrella, name):
    # Mount only the peers whose namespace prefixes the tool's name.
    try:
        spaces = [ns for _pip, _imp, ns in umbrella._iter_registry()]
    except BaseException:
        return
    mine = [ns for ns in spaces if name.startswith(ns.replace("-", "_") + "_")]
    if mine:
        for ns in spaces:
            if ns not in mine:
                os.environ["SCITEX_MCP_USE_" + ns.upper().replace("-", "_")] = "0"


async def in_process_run(op, name, args):
    # None: this scitex cannot serve it in process (no builder, or no such tool).
    try:
        from fastmcp import Client
        from scitex import _mcp as umbrella
        build = umbrella.get_server
    except BaseException:
        return None
    if op == "call":
        narrow(umbrella, name)
    server = build()
    if server is None:
        return None
    async with Client(server) as client:
        tools = await client.list_tools()
        if op == "list":
            return listed(tools)
        if name not in {t.name for t in tools}:
            return None
        return called(await client.call_tool_mcp(name, args))


async def stdio_run(op, name, args, env):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=server_command(), args=["mcp", "start"],
        env=env, cwd=os.getcwd(),
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            if op == "list":
                return listed((await session.list_tools()).tools)
            return called(await session.call_tool(name, args))


def bounded(work, seconds):
    # The building runs in a daemon thread: a wedged import cannot outlive us.
    box = {}

    def target():
        try:
            box["out"] = asyncio.run(asyncio.wait_for(work(), seconds))
        except BaseException as exc:
            box["exc"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(None if seconds is None else seconds + 2)
    if thread.is_alive():
        raise asyncio.TimeoutError
    if "exc" in box:
        raise box["exc"]
    return box.get("out")


def session_run(op, name, args, timeout):
    # A package that loads slower than this is left out of the session; the
    # default (8 s) is too short for a cold start.
    os.environ.setdefault("SCITEX_MCP_PEER_TIMEOUT", "60")
    env = dict(os.environ)
    end = None if timeout is None else time.monotonic() + timeout
    out = bounded(lambda: in_process_run(op, name, args), timeout)
    if out is not None:
        return out
    left = None if end is None else max(0.0, end - time.monotonic())
    return bounded(lambda: stdio_run(op, name, args, env), left)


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
        out = session_run(op, name, args, timeout)
    except asyncio.TimeoutError:
        out = {"is_error": True, "content": [f"No answer within {timeout:.0f} s."]}
    except BaseException as exc:
        out = {"is_error": True, "content": [f"{type(exc).__name__}: {exc}"[:500]]}
    emit(out)


main(sys.argv[1:])
sys.stderr.flush()
os._exit(0)  # a thread left behind (a wedged import, a tool's worker) must not hold the exit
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
    is the result's own (``user_workspace.run_for_project``: the Workspace was
    stopped under the run), else names the exit code when it was not 0, and
    the end of the output.
    """
    stdout = str(result.get("stdout") or "")
    lines = [line for line in stdout.splitlines() if MARK in line]
    if not lines and result.get("error"):
        return None, str(result["error"])
    if not lines:
        code = result.get("returncode")
        tail = (stdout.strip() or str(result.get("stderr") or "").strip())[-300:]
        why = f"exited with code {code}" if code not in (0, None) else "gave no result"
        error = f"The SciTeX tool {why}." + (f" {tail}" if tail else "")
        return None, explain_disk_full(error)
    try:
        return json.loads(lines[-1].split(MARK, 1)[1]), ""
    except ValueError:
        return None, "The SciTeX tool's result could not be read."


#: ENOSPC, with the path Python names after it (if any).
_DISK_FULL = re.compile(r"No space left on device(?::\s*['\"]([^'\"]*))?")


def explain_disk_full(error: str) -> str:
    """*error*, first saying the Workspace is out of temporary space when it
    is ENOSPC (unless it names a file in the home, which is other storage)."""
    full = _DISK_FULL.search(error)
    if not full or (full.group(1) or "").startswith("/home/"):
        return error
    return (
        "The SciTeX Workspace is out of temporary space. Delete files in /tmp, "
        f"or stop and start the Workspace to clear it. ({error})"
    )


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
            return explain_disk_full(item.strip()[:500])
    return "The SciTeX tool reported an error."


# EOF
