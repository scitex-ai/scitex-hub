"""Keep legacy deep bindings fixed while admitting literal public Writer consumers."""

import ast
from pathlib import Path

import pytest

# Existing wrapper migration debt only. New consumers get no filename exemption.
GRANDFATHERED_SCITEX_WRITER_IMPORTERS = frozenset(
    {
        "apps/workspace/writer_app/views/editor/api/compilation_full_job.py",
        "apps/workspace/writer_app/views/overleaf/api.py",
        "apps/workspace/writer_app/services/compiler.py",
        "apps/workspace/writer_app/services/writer/compilation.py",
        "apps/infra/project_app/services/writer_workspace_layout.py",
    }
)

#: Scripts that run in a user's project: the files of the example project, and
#: the assistant's recorded comparison. The Hub itself never imports them
#: (tested below).
PROJECT_CONTENT = (
    "apps/infra/project_app/showcase_payload/",
    "apps/infra/llm_app/assistant/small_tools/payload/",
)


def _writer_imports(source):
    found = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.ImportFrom)
            and (node.module or "").split(".")[0] == "scitex_writer"
        ):
            found.append(node)
        elif isinstance(node, ast.Import) and any(
            alias.name.split(".")[0] == "scitex_writer" for alias in node.names
        ):
            found.append(node)
        elif isinstance(node, ast.Call) and node.args:
            literal = node.args[0]
            if not isinstance(literal, ast.Constant) or not isinstance(
                literal.value, str
            ):
                continue
            if literal.value.split(".")[0] != "scitex_writer":
                continue
            function = node.func
            if (
                isinstance(function, ast.Name)
                and function.id == "__import__"
                or isinstance(function, ast.Attribute)
                and function.attr == "import_module"
            ):
                found.append(node)
    return found


#: Writer's published host ports, each as (module, exact names imported):
#: the Writer facade, and the claim-store port a host uses to hand writer the
#: project's own store (scitex-writer >= 2.49.9: ``claims_store_scope``); since
#: 2.60.0 also a paper's claims and the finished compile jobs.
#: Literal and exact: an alias, an extra name or a deeper module is refused.
PUBLIC_WRITER_PORTS = frozenset(
    {
        ("scitex_writer", (("Writer", None),)),
        # Which files its import of a finished paper takes; absent: none.
        ("scitex_writer.migration", (("PAPER_SUFFIXES", None),)),
        (
            "scitex_writer.compile",
            (("ClaimsStore", None), ("claims_store_scope", None)),
        ),
        ("scitex_writer.compile", (("finished_jobs", None),)),
        (
            "scitex_writer.claims",
            (("add_claims", None), ("load_claims", None), ("render_claims", None)),
        ),
        ("scitex_writer.claims", (("load_claims", None),)),
    }
)


def _is_public_port(node):
    return (
        isinstance(node, ast.ImportFrom)
        and node.level == 0
        and (
            node.module,
            tuple(sorted((alias.name, alias.asname) for alias in node.names)),
        )
        in PUBLIC_WRITER_PORTS
    )


def _public_writer_only(imports):
    return bool(imports) and all(_is_public_port(node) for node in imports)


def test_new_hub_consumers_use_the_literal_public_writer_port():
    root = Path(__file__).resolve().parents[4]
    found = {}
    for base in ("apps", "config"):
        for path in (root / base).rglob("*.py"):
            source = path.read_text()
            if "scitex_writer" not in source:
                continue
            if path.relative_to(root).as_posix().startswith(PROJECT_CONTENT):
                continue
            imports = _writer_imports(source)
            if imports:
                found[path.relative_to(root).as_posix()] = imports
    assert GRANDFATHERED_SCITEX_WRITER_IMPORTERS <= found.keys()
    unauthorized = [
        path
        for path, imports in found.items()
        if path not in GRANDFATHERED_SCITEX_WRITER_IMPORTERS
        and not _public_writer_only(imports)
    ]
    assert unauthorized == [], unauthorized


def test_the_hub_never_imports_the_example_projects_scripts():
    root = Path(__file__).resolve().parents[4]
    importers = [
        path.relative_to(root).as_posix()
        for base in ("apps", "config")
        for path in (root / base).rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        and "showcase_payload" in ast.unparse(node)
    ]
    assert importers == []


def _imports_the_small_tools_payload(path, node):
    """Also by a relative import from inside the small tools."""
    text = ast.unparse(node)
    return "payload" in text and ("small_tools" in text or "small_tools" in path.parts)


def test_the_hub_never_imports_the_assistants_project_script():
    root = Path(__file__).resolve().parents[4]
    importers = [
        path.relative_to(root).as_posix()
        for base in ("apps", "config")
        for path in (root / base).rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        and _imports_the_small_tools_payload(path, node)
    ]
    assert importers == []


@pytest.mark.parametrize(
    "source",
    ["from .payload import compare_groups", "from . import payload"],
)
def test_a_relative_import_of_the_project_script_is_found(source):
    path = Path("apps/infra/llm_app/assistant/small_tools/tools.py")
    assert _imports_the_small_tools_payload(path, ast.parse(source).body[0])


def test_literal_claims_store_port_is_admitted():
    source = "from scitex_writer.compile import ClaimsStore, claims_store_scope"
    assert _public_writer_only(_writer_imports(source))


@pytest.mark.parametrize(
    "source",
    [
        "from scitex_writer.claims import add_claims, load_claims, render_claims",
        "from scitex_writer.compile import finished_jobs",
    ],
)
def test_the_ports_of_claims_and_finished_jobs_are_admitted(source):
    # Arrange
    imports = _writer_imports(source)
    # Act
    public = _public_writer_only(imports)
    # Assert
    assert public


def test_literal_public_writer_coordination_is_admitted():
    source = "from scitex_writer import Writer\nw = Writer(path, git_strategy=None)\nw.read_section('abstract')"
    assert _public_writer_only(_writer_imports(source))


@pytest.mark.parametrize(
    "source",
    [
        "import scitex_writer",
        "from scitex_writer._writer import Writer",
        "from scitex_writer import ensure_workspace",
        "from scitex_writer import Writer, ensure_workspace",
        "from scitex_writer import *",
        "from scitex_writer import Writer as Alternate",
        "__import__('scitex_writer._writer')",
        "importlib.import_module('scitex_writer._writer')",
        "from scitex_writer.compile import manuscript",
        "from scitex_writer._rest._pool import finished_jobs",
        "from scitex_writer._mcp.handlers._claim import add_claims",
        "from scitex_writer.compile import claims_store_scope as scope",
        "from scitex_writer._mcp.handlers._claim_clew import claims_store_scope",
    ],
)
def test_unproven_or_deep_writer_bindings_are_refused(source):
    assert not _public_writer_only(_writer_imports(source))
