"""The server's ``git`` starts nothing that a project's own files name.

Real git, real repositories in a temporary folder. Each case first shows that
plain git does start the marker program, so the check cannot pass by accident.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

SOURCE = Path(__file__).resolve().parents[2] / "deployment/docker/common/git"
REAL = "/usr/bin/git"

pytestmark = pytest.mark.skipif(
    not (os.path.exists(REAL) and os.path.isdir("/usr/lib/git-core")),
    reason="needs Debian's git",
)


@pytest.fixture
def server_git(tmp_path):
    """The wrapper, installed the way the image installs it."""
    target = tmp_path / "server"
    subprocess.run(
        ["sh", str(SOURCE / "install.sh"), str(target / "bin"), str(target / "exec")],
        check=True,
    )
    return target


@pytest.fixture
def run(server_git, tmp_path):
    temp = tmp_path / "temp"
    temp.mkdir()

    def call(*arguments, cwd, real=False, **extra):
        environment = {
            "PATH": "/usr/bin:/bin" if real else f"{server_git / 'bin'}:/usr/bin:/bin",
            "HOME": str(tmp_path),
            "TMPDIR": str(temp),
            "SCITEX_GIT_EXEC_PATH": str(server_git / "exec"),
            "GIT_AUTHOR_NAME": "a",
            "GIT_AUTHOR_EMAIL": "a@example.org",
            "GIT_COMMITTER_NAME": "a",
            "GIT_COMMITTER_EMAIL": "a@example.org",
            **extra,
        }
        return subprocess.run(
            ["git", *arguments],
            cwd=cwd,
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
        )

    call.temp = temp
    return call


@pytest.fixture
def project(tmp_path, run):
    root = tmp_path / "project"
    root.mkdir()
    assert run("init", "-q", "-b", "main", cwd=root, real=True).returncode == 0
    (root / "a.txt").write_text("one\n")
    (root / "folder").mkdir()
    (root / "folder" / "b.txt").write_text("one\n")
    run("add", "-A", cwd=root, real=True)
    assert run("commit", "-q", "-m", "first", cwd=root, real=True).returncode == 0
    return root


@pytest.fixture
def marker(tmp_path):
    """``(program that leaves a mark, the mark)``; the program passes stdin on."""
    mark = tmp_path / "MARK"
    program = tmp_path / "program"
    program.write_text(f"#!/bin/sh\ntouch '{mark}'\ntimeout 2 cat 2>/dev/null\nexit 0\n")
    program.chmod(0o755)
    return program, mark


def _set(root, *pairs):
    for key, value in pairs:
        subprocess.run([REAL, "-C", str(root), "config", key, str(value)], check=True)


def _change(root):
    (root / "a.txt").write_text("two\n")


def _fsmonitor(root, program):
    _set(root, ("core.fsmonitor", program))
    return ["status", "--porcelain"]


def _clean_filter(root, program):
    _set(root, ("filter.x.clean", program))
    (root / ".gitattributes").write_text("*.txt filter=x\n")
    _change(root)
    return ["status", "--porcelain"]


def _filter_in_info(root, program):
    _set(root, ("filter.x.clean", program))
    (root / ".git" / "info").mkdir(exist_ok=True)
    (root / ".git" / "info" / "attributes").write_text("*.txt filter=x\n")
    _change(root)
    return ["add", "-A"]


def _smudge_filter(root, program):
    _set(root, ("filter.x.smudge", program))
    (root / ".gitattributes").write_text("*.txt filter=x\n")
    (root / "a.txt").unlink()
    return ["checkout", "--", "a.txt"]


def _external_diff(root, program):
    _set(root, ("diff.external", program))
    _change(root)
    return ["diff"]


def _diff_driver(root, program):
    _set(root, ("diff.x.command", program))
    (root / ".gitattributes").write_text("*.txt diff=x\n")
    _change(root)
    return ["diff"]


def _textconv(root, program):
    _set(root, ("diff.x.textconv", program))
    (root / ".gitattributes").write_text("*.txt diff=x\n")
    _change(root)
    return ["diff"]


def _included(root, program):
    (root / "more.ini").write_text(f'[core]\n\tfsmonitor = "{program}"\n')
    _set(root, ("include.path", root / "more.ini"))
    return ["status"]


def _worktree_config(root, program):
    _set(root, ("extensions.worktreeConfig", "true"))
    (root / ".git" / "config.worktree").write_text(
        f'[core]\n\tfsmonitor = "{program}"\n'
    )
    return ["status"]


def _hook(root, program):
    hooks = root / ".git" / "hooks"
    hooks.mkdir(exist_ok=True)
    shutil.copy(program, hooks / "pre-commit")
    _change(root)
    return ["commit", "-q", "-a", "-m", "second"]


def _hooks_path(root, program):
    folder = root / "my-hooks"
    folder.mkdir()
    shutil.copy(program, folder / "post-commit")
    _set(root, ("core.hooksPath", folder))
    _change(root)
    return ["commit", "-q", "-a", "-m", "second"]


def _signing_program(root, program):
    _set(root, ("gpg.program", program), ("commit.gpgsign", "true"))
    _change(root)
    return ["commit", "-q", "-a", "-m", "second"]


def _editor(root, program):
    _set(root, ("core.editor", program))
    _change(root)
    return ["commit", "-q", "-a"]


def _ssh_command(root, program):
    _set(
        root,
        ("core.sshCommand", program),
        ("remote.origin.url", "ssh://git@127.0.0.1:1/x.git"),
        ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"),
    )
    return ["fetch", "origin"]


def _receiving_folder(root, program):
    """A remote that is a folder on the server: pushing runs that folder's hooks."""
    other = root.parent / "other.git"
    subprocess.run([REAL, "init", "-q", "--bare", str(other)], check=True)
    (other / "hooks").mkdir(exist_ok=True)
    shutil.copy(program, other / "hooks" / "post-receive")
    _set(root, ("remote.origin.url", other))
    return ["push", "origin", "main"]


def _submodule(root, program):
    """A nested repository listed in the index has settings of its own."""
    inner = root / "inner"
    inner.mkdir()
    git = [
        REAL,
        "-C",
        str(inner),
        "-c",
        "user.name=a",
        "-c",
        "user.email=a@example.org",
    ]
    subprocess.run([*git, "init", "-q"], check=True)
    (inner / "c.txt").write_text("one\n")
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "inner"], check=True)
    subprocess.run(
        [REAL, "-C", str(root), "add", "inner"], check=True, capture_output=True
    )
    _set(inner, ("core.fsmonitor", program))
    (inner / "c.txt").write_text("two\n")
    return ["status", "--porcelain"]


ATTEMPTS = [
    _fsmonitor, _clean_filter, _filter_in_info, _smudge_filter, _external_diff,
    _diff_driver, _textconv, _included, _worktree_config, _hook, _hooks_path,
    _signing_program, _editor, _ssh_command, _receiving_folder, _submodule,
]  # fmt: skip


@pytest.mark.parametrize("attempt", ATTEMPTS, ids=lambda f: f.__name__.strip("_"))
def test_plain_git_does_start_the_program(attempt, project, marker, run):
    """The control: without it, the next test could pass for the wrong reason."""
    # Arrange
    program, mark = marker
    command = attempt(project, program)
    mark.unlink(missing_ok=True)
    # Act
    run(*command, cwd=project, real=True)
    # Assert
    assert mark.exists()


@pytest.mark.parametrize("attempt", ATTEMPTS, ids=lambda f: f.__name__.strip("_"))
def test_the_servers_git_does_not_start_it(attempt, project, marker, run):
    # Arrange
    program, mark = marker
    command = attempt(project, program)
    mark.unlink(missing_ok=True)
    # Act
    run(*command, cwd=project)
    # Assert
    assert not mark.exists()


READING = [
    ["status"],
    ["status", "--porcelain=v2", "--branch"],
    ["diff"],
    ["diff", "--cached", "--stat"],
    ["log", "--format=%an|%s|%H", "--", "a.txt"],
    ["log", "-g", "--format=%gs"],
    ["show", "--stat", "HEAD"],
    ["branch", "-a"],
    ["branch", "--show-current"],
    ["blame", "--porcelain", "a.txt"],
    ["rev-parse", "--abbrev-ref", "HEAD"],
    ["rev-list", "--count", "HEAD"],
    ["ls-files", "--others", "--exclude-standard"],
    ["ls-tree", "-r", "HEAD"],
    ["remote", "-v"],
    ["remote", "get-url", "origin"],
    ["config", "--get", "user.name"],
    ["merge-tree", "main", "topic"],
    ["diff", "main...topic"],
    ["log", "no-such-branch"],
]



def _without_now(text):
    """``blame`` dates uncommitted lines with the current second; two runs may differ in it."""
    return re.sub(
        r"(Not Committed Yet\n.*\n(?:author|committer)-time) \d+", r"\1 NOW", text
    )


@pytest.mark.parametrize("folder", [".", "folder"])
@pytest.mark.parametrize("command", READING, ids=" ".join)
def test_ordinary_commands_answer_as_before(command, folder, project, run):
    # Arrange
    _set(
        project,
        ("user.name", 'Ägypten "x" \\ y'),
        ("remote.origin.url", "https://example.org/a b.git"),
        ("branch.main.remote", "origin"),
        ("branch.main.merge", "refs/heads/main"),
    )
    (project / ".git" / "info").mkdir(exist_ok=True)
    (project / ".git" / "info" / "exclude").write_text("ignored.txt\n")
    (project / "ignored.txt").write_text("x")
    (project / "日本語.txt").write_text("x")
    run("branch", "topic", cwd=project, real=True)
    run("pack-refs", "--all", cwd=project, real=True)
    _change(project)
    plain = run(*command, cwd=project / folder, real=True)
    # Act
    ours = run(*command, cwd=project / folder)
    # Assert
    assert (ours.returncode, _without_now(ours.stdout), ours.stderr) == (
        plain.returncode,
        _without_now(plain.stdout),
        plain.stderr,
    )


@pytest.fixture
def worked_on(project, run):
    """A repository after a day of ordinary work through the server's git."""

    def step(*arguments):
        done = run(*arguments, cwd=project)
        assert done.returncode == 0, (arguments, done.stderr)

    _change(project)
    step("add", ".")
    step("commit", "-q", "-m", "second")
    step("checkout", "-q", "-b", "topic")
    (project / "a.txt").write_text("three\n")
    step("commit", "-q", "-a", "-m", "third")
    step("checkout", "-q", "main")
    step("merge", "-q", "--no-ff", "-m", "joined", "topic")
    step("tag", "v1")
    step("pack-refs", "--all")
    return project


def test_commits_land_in_the_real_repository(worked_on, run):
    # Arrange
    command = ("log", "--format=%s", "--first-parent", "v1")
    # Act
    seen = run(*command, cwd=worked_on, real=True)
    # Assert
    assert seen.stdout.split() == ["joined", "second", "first"]


def test_the_index_is_the_real_one(worked_on, run):
    # Arrange
    command = ("status", "--porcelain")
    # Act
    seen = run(*command, cwd=worked_on, real=True)
    # Assert
    assert seen.stdout == ""


def test_the_history_of_a_branch_is_logged(worked_on, run):
    # Arrange
    command = ("reflog", "main")
    # Act
    seen = run(*command, cwd=worked_on, real=True)
    # Assert
    assert "merge topic" in seen.stdout


def test_the_repository_stays_sound(worked_on, run):
    # Arrange
    command = ("fsck", "--strict")
    # Act
    seen = run(*command, cwd=worked_on, real=True)
    # Assert
    assert seen.returncode == 0


def test_push_and_fetch_over_a_connection_work(project, run, tmp_path):
    """A remote that is not a folder on the server (here: git's own daemon)."""
    # Arrange
    import socket

    base = tmp_path / "served"
    subprocess.run([REAL, "init", "-q", "--bare", str(base / "x.git")], check=True)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    daemon = subprocess.Popen(
        [REAL, "daemon", "--listen=127.0.0.1", f"--port={port}", "--export-all",
         "--enable=receive-pack", f"--base-path={base}", str(base)],
        stderr=subprocess.DEVNULL,
    )  # fmt: skip
    try:
        for _ in range(100):
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.05)
        _set(
            project,
            ("remote.origin.url", f"git://127.0.0.1:{port}/x.git"),
            ("remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*"),
        )
        # Act
        pushed = run("push", "-u", "origin", "main", cwd=project)
        fetched = run("fetch", "origin", cwd=project)
    finally:
        daemon.terminate()
        daemon.wait()
    upstream = run("rev-parse", "--abbrev-ref", "main@{upstream}", cwd=project, real=True)
    # Assert
    assert (pushed.returncode, fetched.returncode, upstream.stdout.strip()) == (
        0,
        0,
        "origin/main",
    ), pushed.stderr


@pytest.mark.parametrize(
    "commands, expected",
    [
        ([("add", "origin", "https://example.org/a.git")], "https://example.org/a.git"),
        (
            [
                ("add", "origin", "https://example.org/a.git"),
                ("set-url", "origin", "https://example.org/b.git"),
            ],
            "https://example.org/b.git",
        ),
        (
            [("add", "origin", "https://example.org/a.git"), ("remove", "origin")],
            "",
        ),
        (
            [
                ("add", "old", "https://example.org/a.git"),
                ("rename", "old", "origin"),
            ],
            "https://example.org/a.git",
        ),
    ],
    ids=["add", "set-url", "remove", "rename"],
)
def test_a_changed_remote_is_saved(commands, expected, project, run):
    # Arrange
    key = "remote.origin.url"
    # Act
    for command in commands:
        run("remote", *command, cwd=project)
    # Assert
    assert run("config", key, cwd=project, real=True).stdout.strip() == expected


def test_settings_left_out_stay_in_the_projects_config(project, run):
    # Arrange
    _set(project, ("alias.x", "status"))
    # Act
    run("remote", "add", "origin", "https://example.org/a.git", cwd=project)
    # Assert
    assert run("config", "alias.x", cwd=project, real=True).stdout.strip() == "status"


def test_the_servers_own_additions_are_not_saved(project, run):
    # Arrange
    before = (project / ".git" / "config").read_text()
    # Act
    run("status", cwd=project)
    run("remote", "add", "origin", "https://example.org/a.git", cwd=project)
    run("remote", "remove", "origin", cwd=project)
    # Assert
    assert (project / ".git" / "config").read_text() == before


def test_settings_from_the_server_still_apply(project, run):
    """The Gitea sign-in arrives as GIT_CONFIG_* and must reach git."""
    # Arrange
    sign_in = {
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_0": "http.https://example.org/.extraHeader",
        "GIT_CONFIG_VALUE_0": "Authorization: Basic x",
        "GIT_CONFIG_KEY_1": "alias.show-it",
        "GIT_CONFIG_VALUE_1": "config --get http.https://example.org/.extraHeader",
    }
    # Act
    seen = run("show-it", cwd=project, **sign_in)
    # Assert
    assert seen.stdout.strip() == "Authorization: Basic x"


def test_outside_a_repository_git_says_so(tmp_path, run):
    # Arrange
    empty = tmp_path / "empty"
    empty.mkdir()
    # Act
    refused = run("status", cwd=empty)
    # Assert
    assert "not a git repository" in refused.stderr


def test_a_new_repository_can_be_made(tmp_path, run):
    # Arrange
    empty = tmp_path / "empty"
    empty.mkdir()
    # Act
    run("init", "-q", cwd=empty)
    # Assert
    assert run("status", "--porcelain", cwd=empty).returncode == 0


def test_a_repository_can_be_cloned(tmp_path, project, run):
    # Arrange
    target = tmp_path / "clone"
    # Act
    run("clone", "-q", str(project), str(target), cwd=tmp_path)
    # Assert
    assert (target / "a.txt").exists()


def _sparse_clone(run, source, target, without=("--filter=blob:none",)):
    """A clone that holds ``folder/`` and ``a.txt``, the way scitex-writer makes it:
    contents are left behind where the source allows it, as our template copy does."""
    _set(source, ("uploadpack.allowFilter", "true"))
    steps = (
        ("clone", "-q", "--depth", "1", *without, "--no-checkout", source.as_uri(), str(target)),
        ("-C", str(target), "sparse-checkout", "set", "--no-cone", "/folder/", "/a.txt"),
        ("-C", str(target), "checkout", "-q", "main"),
    )
    for step in steps:
        done = run(*step, cwd=source)
        assert done.returncode == 0, done.stderr


@pytest.mark.parametrize(
    "without", [(), ("--filter=blob:none",), ("--filter", "blob:none")]
)
def test_a_sparse_checkout_holds_the_files_asked_for(tmp_path, project, run, without):
    """A new project's Writer workspace had folders and no files (2026-12-22)."""
    # Arrange
    (project / "left-out.txt").write_text("one\n")
    (project / "folder" / "deeper").mkdir()
    (project / "folder" / "deeper" / "c.txt").write_text("one\n")
    run("add", "-A", cwd=project, real=True)
    run("commit", "-q", "-m", "more", cwd=project, real=True)
    target = tmp_path / "sparse"
    # Act
    _sparse_clone(run, project, target, without)
    files = {p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()}
    # Assert
    assert {f for f in files if not f.startswith(".git/")} == {
        "a.txt",
        "folder/b.txt",
        "folder/deeper/c.txt",
    }


def test_a_sparse_checkout_reads_as_unchanged(tmp_path, project, run):
    # Arrange
    target = tmp_path / "sparse"
    _sparse_clone(run, project, target)
    # Act
    status = run("status", "--porcelain", cwd=target)
    # Assert
    assert (status.returncode, status.stdout) == (0, "")


def test_a_program_named_for_one_work_tree_does_not_start(
    tmp_path, project, run, marker
):
    """``.git/config.worktree`` is as much the project's as ``.git/config``."""
    # Arrange
    program, mark = marker
    target = tmp_path / "sparse"
    _sparse_clone(run, project, target)
    subprocess.run(
        [REAL, "-C", str(target), "config", "--worktree", "core.fsmonitor", program],
        check=True,
    )
    run("status", cwd=target, real=True)
    started_by_plain_git = mark.exists()
    mark.unlink()
    # Act
    run("status", cwd=target)
    # Assert
    assert (started_by_plain_git, mark.exists()) == (True, False)


def test_the_work_tree_is_the_projects_own_folder(tmp_path, project, run):
    """core.worktree could name any folder on the server."""
    # Arrange
    other = tmp_path / "somebody-else"
    other.mkdir()
    (other / "private.txt").write_text("x")
    _set(project, ("core.worktree", other))
    # Act
    seen = run("status", "--porcelain", cwd=project)
    # Assert
    assert "private.txt" not in seen.stdout


def test_an_unknown_repository_format_is_refused(project, run):
    # Arrange
    _set(
        project,
        ("core.repositoryformatversion", "1"),
        ("extensions.partialClone", "x"),
    )
    # Act
    refused = run("status", cwd=project)
    # Assert
    assert "not supported" in refused.stderr


def test_nothing_is_left_behind(project, run):
    # Arrange
    commands = (["status"], ["log", "no-such-branch"], ["diff"])
    # Act
    for command in commands:
        run(*command, cwd=project)
    deadline = time.monotonic() + 10
    while (left := list(run.temp.glob("*/*"))) and time.monotonic() < deadline:
        time.sleep(0.02)
    # Assert
    assert left == []


def _runs(pid: str) -> bool:
    """Whether the process still runs. One that has ended keeps its entry in
    /proc until it is collected, which not every container's first process does."""
    try:
        status = Path("/proc", pid, "stat").read_text()
    except (FileNotFoundError, ProcessLookupError):
        return False
    return status.rpartition(")")[2].split()[0] not in "ZX"


@pytest.mark.parametrize("command", ["status", "fetch"])
def test_a_stopped_call_stops_git_itself(command, server_git, project, run, tmp_path):
    """The Hub stops a call after a time limit. Nothing may run on after that."""
    # Arrange
    pid = tmp_path / "pid"
    slow = tmp_path / "slow"
    slow.write_text(f"#!/bin/sh\necho $PPID > '{pid}'\nexec sleep 300\n")
    slow.chmod(0o755)
    _set(project, ("remote.origin.url", "ssh://git@127.0.0.1:1/x.git"))
    environment = {
        **os.environ,
        "PATH": f"{server_git / 'bin'}:/usr/bin:/bin",
        "TMPDIR": str(run.temp),
        "SCITEX_GIT_EXEC_PATH": str(server_git / "exec"),
        "GIT_SSH_COMMAND": str(slow),
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.fsmonitor",
        "GIT_CONFIG_VALUE_0": str(slow) if command == "status" else "false",
    }
    call = subprocess.Popen(
        ["git", command], cwd=project, env=environment, stderr=subprocess.DEVNULL
    )
    deadline = time.monotonic() + 30
    while not (pid.exists() and pid.read_text().strip()):
        assert time.monotonic() < deadline, "the slow program never started"
        time.sleep(0.02)
    parent = pid.read_text().strip()
    assert _runs(parent)
    # Act
    call.kill()
    call.wait()
    while _runs(parent) and time.monotonic() < deadline:
        time.sleep(0.02)
    # Assert
    assert not _runs(parent)


def test_an_incomplete_installation_refuses_to_run(project, run):
    # Arrange
    missing = "/nonexistent"
    # Act
    refused = run("status", cwd=project, SCITEX_GIT_EXEC_PATH=missing)
    # Assert
    assert "not installed completely" in refused.stderr


def test_gitpython_uses_it(server_git, project, marker, monkeypatch):
    # Arrange
    git = pytest.importorskip("git")
    program, mark = marker
    _set(project, ("core.fsmonitor", program))
    monkeypatch.setenv("PATH", f"{server_git / 'bin'}:/usr/bin:/bin")
    monkeypatch.setenv("SCITEX_GIT_EXEC_PATH", str(server_git / "exec"))
    # Act
    git.Repo(project).git.status("--porcelain")
    # Assert
    assert not mark.exists()
