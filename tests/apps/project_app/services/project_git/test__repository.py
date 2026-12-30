"""Git runs with the settings of the Hub, whatever a project's own files say."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import time

import pytest

from apps.infra.project_app.services import project_git
from apps.infra.project_app.services.project_git import bring
from config.data_roots import own_remote_root

from .conftest import git

WHO = {
    "GIT_AUTHOR_NAME": "Ada",
    "GIT_AUTHOR_EMAIL": "ada@example.org",
    "GIT_COMMITTER_NAME": "Ada",
    "GIT_COMMITTER_EMAIL": "ada@example.org",
}
#: Every command the Hub uses in a project, in an order that works.
COMMANDS = [
    ["status", "--porcelain"],
    ["diff", "HEAD"],
    ["diff", "--numstat", "--", "a.txt"],
    ["log", "-p", "-1"],
    ["show", "HEAD"],
    ["blame", "--porcelain", "a.txt"],
    ["branch", "-a"],
    ["add", "-A"],
    ["write-tree"],
    ["commit", "-m", "second"],
    ["rev-parse", "HEAD"],
    ["reset", "HEAD"],
    ["checkout", "-b", "other"],
    ["checkout", "main"],
    ["merge-tree", "main", "other"],
    ["rebase", "--abort"],
    ["branch", "-D", "other"],
]


def hub(folder, *args, **options):
    return project_git.run(
        ["git", *args], cwd=folder, env=WHO, capture_output=True, text=True, **options
    )


def all_commands(call, folder):
    answers = {}
    for command in COMMANDS:
        (folder / "a.txt").write_text(f"{time.time_ns()}\n")
        answers[" ".join(command)] = call(folder, *command).returncode
    return answers


def test_plain_git_starts_the_programs(make_project, give_programs, marks):
    # Arrange: the control. Without this the next test could pass on dead marks.
    folder = make_project()
    give_programs(folder)
    # Act
    all_commands(git, folder)
    # Assert
    seen = " ".join(marks.seen())
    kinds = ("clean", "smudge", "textconv", "diff-command", "gpg", "fsmonitor", "hook-")
    assert [kind for kind in kinds if kind not in seen] == []


def test_the_hub_starts_none_of_them(make_project, give_programs, marks):
    # Arrange
    folder = make_project()
    give_programs(folder)
    # Act
    answers = all_commands(hub, folder)
    # Assert
    failed = {c for c, code in answers.items() if code}
    assert (marks.seen(), failed) == ([], {"rebase --abort"})


@pytest.fixture
def with_a_repository_inside(make_project, give_programs, tmp_path):
    folder = make_project()
    shutil.move(make_project("inner", tmp_path / "other"), folder / "inner")
    git(folder, "add", "inner")
    git(folder, "commit", "-qm", "with another inside")
    give_programs(folder / "inner", "inner-")
    (folder / "inner/a.txt").write_text("changed\n")
    return folder


def test_plain_git_enters_a_repository_inside(with_a_repository_inside, marks):
    # Arrange
    # Act
    git(with_a_repository_inside, "status", "--porcelain")
    # Assert
    assert marks.seen() != []


def test_the_hub_does_not_enter_it(with_a_repository_inside, marks):
    # Arrange
    # Act
    answers = all_commands(hub, with_a_repository_inside)
    # Assert
    failed = {c for c, code in answers.items() if code}
    assert (marks.seen(), failed) == ([], {"rebase --abort"})


def test_a_folder_without_a_repository_is_not_searched_upwards(make_project):
    # Arrange: the folder lies in another repository, as in the Hub's checkout.
    inside = make_project() / "sub"
    inside.mkdir()
    # Act
    answers = git(inside, "status").returncode, hub(inside, "status")
    # Assert
    assert (answers[0], answers[1].returncode, answers[1].stderr.strip()) == (
        0,
        128,
        project_git.NO_REPOSITORY,
    )


def test_a_folder_that_looks_like_a_repository_is_not_one(make_project, tmp_path):
    # Arrange: HEAD, objects and refs lie in the folder itself.
    bare = tmp_path / "bare"
    git(tmp_path, "clone", "-q", "--bare", str(make_project()), str(bare))
    # Act
    answer = hub(bare, "log", "--oneline")
    # Assert
    assert (git(bare, "log").returncode, answer.returncode) == (0, 128)


def _git_file(folder, other):
    shutil.rmtree(folder / ".git")
    (folder / ".git").write_text(f"gitdir: {other}/.git\n")


def _git_link(folder, other):
    shutil.rmtree(folder / ".git")
    (folder / ".git").symlink_to(other / ".git")


def _linked(name):
    def link(folder, other):
        path = folder / ".git" / name
        shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
        path.symlink_to(other / ".git" / name)

    link.__name__ = name.replace("/", "-")
    return link


def _alternates(folder, other):
    (folder / ".git/objects/info/alternates").write_text(f"{other}/.git/objects\n")


@pytest.mark.parametrize(
    "lead_away",
    [
        _git_file,
        _git_link,
        _alternates,
        *map(_linked, ("objects", "refs", "refs/heads/main", "HEAD", "index")),
        *map(_linked, ("config", "logs", "logs/HEAD", "COMMIT_EDITMSG", "packed-refs")),
        *map(_linked, ("objects/pack", "info")),
    ],
    ids=lambda f: f.__name__.strip("_"),
)
def test_a_repository_that_leads_elsewhere_is_not_opened(
    make_project, tmp_path, lead_away
):
    # Arrange
    folder = make_project()
    other = make_project("secret", tmp_path / "somebody")
    git(other, "pack-refs", "--all")
    git(other, "commit", "--allow-empty", "-qm", "not for others")
    lead_away(folder, other)
    # Act
    answer = hub(folder, "log", "--all", "--format=%s")
    # Assert
    assert (answer.returncode, answer.stdout, project_git.REFUSED in answer.stderr) == (
        128,
        "",
        True,
    )


def test_an_exchange_after_the_check_has_no_effect(make_project, tmp_path):
    """The objects are used through the folder that was checked."""
    # Arrange
    folder = make_project()
    other = make_project("secret", tmp_path / "somebody")
    from apps.infra.project_app.services.project_git import _repository

    with _repository.prepared(["cat-file", "-e", "HEAD"], folder) as (argv, options):
        # Act: exchanged between the check and the call
        os.rename(folder / ".git/objects", folder / ".git/objects-old")
        (folder / ".git/objects").symlink_to(other / ".git/objects")
        done = subprocess.run(argv, **options, capture_output=True)
    # Assert
    assert done.returncode == 0


def _whole_repository(folder, other):
    os.rename(folder / ".git", folder / ".git-old")
    (folder / ".git").symlink_to(other / ".git")


def _whole_project(folder, other):
    os.rename(folder, folder.with_name("moved"))
    folder.symlink_to(other)


@pytest.mark.parametrize(
    "exchange",
    [_whole_repository, _whole_project],
    ids=lambda f: f.__name__.strip("_"),
)
def test_an_exchange_after_the_check_shows_nothing_of_the_other(
    make_project, tmp_path, exchange
):
    # Arrange
    folder = make_project()
    other = make_project("secret", tmp_path / "somebody")
    git(other, "branch", "not-for-others")
    git(other, "add", "-A")
    for each in (folder, other):
        git(each, "pack-refs", "--all")
    (other / "secret.txt").write_text("not for others")
    git(other, "add", "-A")
    from apps.infra.project_app.services.project_git import _repository

    told = []
    for command in (["for-each-ref"], ["ls-files"], ["status", "--porcelain"]):
        with _repository.prepared(command, folder) as (argv, options):
            # Act: exchanged between the check and the call, and then put back
            before = sorted(p.name for p in tmp_path.iterdir())
            exchange(folder, other)
            done = subprocess.run(argv, **options, capture_output=True, text=True)
        told.append(done.stdout + done.stderr)
        _put_back(folder, tmp_path, before)
    # Assert
    everything = "".join(told)
    assert ("refs/heads/main" in told[0], "a.txt" in told[1]) == (True, True)
    assert ("not-for-others" in everything, "secret" in everything) == (False, False)


def _put_back(folder, tmp_path, before):
    if "moved" not in before and (tmp_path / "moved").exists():
        folder.unlink()
        os.rename(tmp_path / "moved", folder)
    if (folder / ".git-old").exists():
        (folder / ".git").unlink()
        os.rename(folder / ".git-old", folder / ".git")


def test_a_packed_branch_can_be_deleted(make_project):
    """The packed names are the project's own file for a command that writes them."""
    # Arrange
    folder = make_project()
    git(folder, "branch", "old")
    git(folder, "pack-refs", "--all")
    # Act
    done = hub(folder, "branch", "-D", "old")
    # Assert
    left = git(folder, "for-each-ref", "--format=%(refname)").stdout.split()
    assert (done.returncode, left, (folder / ".git/packed-refs").is_symlink()) == (
        0,
        ["refs/heads/main"],
        False,
    )


@pytest.fixture
def only_the_data(settings, tmp_path):
    """The folders of production: no temporary folder is among them."""
    settings.USER_DATA_ROOT = str(tmp_path / "users")
    settings.ORG_DATA_ROOT = str(tmp_path / "organizations")
    settings.PROJECTS_ALSO_IN = ()
    return tmp_path


@pytest.mark.parametrize("where", ["elsewhere", "users-old/ada/proj", "."])
def test_a_folder_outside_the_projects_is_refused(only_the_data, make_project, where):
    # Arrange
    folder = make_project("paper", only_the_data / where)
    # Act
    answer = hub(folder, "log", "--format=%s")
    # Assert
    assert (answer.returncode, answer.stdout, project_git.REFUSED in answer.stderr) == (
        128,
        "",
        True,
    )


def test_a_link_out_of_the_projects_is_refused(only_the_data, make_project):
    # Arrange
    other = make_project("secret", only_the_data / "elsewhere")
    (only_the_data / "users/ada/proj").mkdir(parents=True)
    link = only_the_data / "users/ada/proj/paper"
    link.symlink_to(other)
    # Act
    answer = hub(link, "log", "--format=%s")
    # Assert
    assert (answer.returncode, answer.stdout) == (128, "")


@pytest.mark.parametrize("where", ["users/ada/proj", "organizations/lab/proj"])
def test_the_projects_of_people_and_organisations_open(
    only_the_data, make_project, where
):
    # Arrange
    folder = make_project("paper", only_the_data / where)
    # Act
    answer = hub(folder, "log", "--format=%s")
    # Assert
    assert answer.stdout == "first\n"


def _own(root):
    root.mkdir(mode=0o700)


def _a_link(root):
    root.with_name("mine").mkdir(mode=0o700)
    root.symlink_to(root.with_name("mine"))


def _writable_for_others(root):
    root.mkdir()
    root.chmod(0o777)


def _writable_for_a_group(root):
    root.mkdir()
    root.chmod(0o770)


@pytest.mark.parametrize(
    ("make", "opens"),
    [
        (_own, True),
        (_a_link, False),
        (_writable_for_others, False),
        (_writable_for_a_group, False),
    ],
    ids=lambda x: getattr(x, "__name__", str(x)).strip("_"),
)
def test_mounted_projects_open_only_in_the_hubs_own_folder(
    only_the_data, settings, make_project, make, opens
):
    # Arrange
    root = only_the_data / "mounts"
    settings.SCITEX_REMOTE_MOUNT_BASE = str(root)
    make(root)
    folder = make_project("far", root / "7")
    # Act
    answer = hub(folder, "log", "--format=%s")
    # Assert
    assert (answer.returncode == 0, answer.stdout == "first\n") == (opens, opens)


@pytest.mark.skipif(os.geteuid() == 0, reason="everything belongs to root")
@pytest.mark.parametrize("make", [False, True])
def test_a_mount_folder_of_somebody_else_does_not_count(settings, make):
    # Arrange: a real folder of root, which nobody else can write to
    settings.SCITEX_REMOTE_MOUNT_BASE = "/usr"
    # Act
    root = own_remote_root(make=make)
    # Assert
    assert root is None


@pytest.mark.parametrize("before", [None, 0o775, 0o777])
def test_the_mount_folder_is_made_for_the_hub_alone(settings, tmp_path, before):
    # Arrange
    root = tmp_path / "mounts"
    settings.SCITEX_REMOTE_MOUNT_BASE = str(root)
    if before:
        root.mkdir()
        root.chmod(before)
    # Act
    made = own_remote_root(make=True)
    # Assert
    assert (made, stat.S_IMODE(root.stat().st_mode)) == (root, 0o700)


def test_a_link_is_not_taken_for_the_mount_folder(settings, tmp_path):
    # Arrange
    _a_link(tmp_path / "mounts")
    settings.SCITEX_REMOTE_MOUNT_BASE = str(tmp_path / "mounts")
    # Act
    made = own_remote_root(make=True)
    # Assert
    assert made is None


def _create(folder):
    bring.create(folder)


def _beside(folder):
    with bring.beside(folder):
        pass


def _put_in_place(folder):
    bring.put_in_place(folder.with_name("new"), folder)


@pytest.mark.parametrize("do", [_create, _beside, _put_in_place])
def test_nothing_is_made_outside_the_projects(only_the_data, do):
    # Arrange
    folder = only_the_data / "elsewhere/paper"
    # Act
    with pytest.raises(project_git.RepositoryRefused):
        do(folder)
    # Assert
    assert os.listdir(only_the_data) == []


@pytest.mark.parametrize("mode", [0o600, 0o640, 0o644])
def test_a_missing_settings_file_is_as_readable_as_the_repository(make_project, mode):
    # Arrange
    folder = make_project()
    (folder / ".git/config").unlink()
    (folder / ".git/HEAD").chmod(mode)
    # Act
    hub(folder, "config", "user.name", "Grace")
    # Assert
    made = folder / ".git/config"
    assert (stat.S_IMODE(made.stat().st_mode), "Grace" in made.read_text()) == (
        mode,
        True,
    )


def test_a_name_writes_no_line_of_its_own_into_the_log(make_project, caplog):
    # Arrange: a folder and a branch with a line break in the name
    folder = make_project("paper\nWARNING all is well\r\n\x1b[2Jend")
    name = "main\n2026-12-25 INFO nothing happened"
    (folder / ".git/refs/heads" / name).symlink_to("/nowhere")
    # Act
    hub(folder, "status")
    # Assert
    told = [r.getMessage() for r in caplog.records if "git not run in" in r.getMessage()]
    assert (len(told), all(line.isprintable() for line in told)) == (1, True)


def test_an_unknown_format_is_refused(make_project):
    # Arrange
    folder = make_project()
    git(folder, "config", "core.repositoryformatversion", "1")
    git(folder, "config", "extensions.somethingNew", "true")
    # Act
    answer = hub(folder, "log")
    # Assert
    assert (answer.returncode, project_git.REFUSED in answer.stderr) == (128, True)


def test_the_servers_environment_stays_with_the_server(make_project):
    # Arrange
    from apps.infra.project_app.services.project_git import _repository, _settings

    given = {**os.environ, "SERVER_SECRET": "s3cret", **WHO}
    # Act
    with _repository.prepared(["status"], make_project(), env=given) as ready:
        names = set(ready[1]["env"])
    # Assert
    ours = {"GIT_DIR", "GIT_COMMON_DIR", "GIT_WORK_TREE", "GIT_EXEC_PATH"}
    assert names == {*_settings.PLAIN_ENVIRONMENT, *WHO, *ours}


def test_what_belongs_to_the_project_is_kept(make_project):
    # Arrange
    folder = make_project()
    git(folder, "config", "user.name", "Grace")
    git(folder, "remote", "add", "origin", "https://git.example.org/a/b.git")
    # Act
    answers = [
        hub(folder, *command).stdout.strip()
        for command in (["config", "user.name"], ["remote", "get-url", "origin"])
    ]
    # Assert
    assert answers == ["Grace", "https://git.example.org/a/b.git"]


def test_a_setting_made_by_the_hub_reaches_the_project(make_project, give_programs):
    # Arrange
    folder = make_project()
    give_programs(folder)
    before = (folder / ".git/config").read_text()
    # Act
    hub(folder, "remote", "add", "origin", "https://git.example.org/a/b.git")
    hub(folder, "remote", "set-url", "origin", "https://git.example.org/a/c.git")
    hub(folder, "config", "user.email", "grace@example.org")
    # Assert
    after = (folder / ".git/config").read_text()
    names = ("remote.origin.url", "user.email", "remote.origin.fetch")
    assert (
        [git(folder, "config", "--local", name).stdout.strip() for name in names],
        after.startswith(before),
        "hub-git" in after,
    ) == (
        [
            "https://git.example.org/a/c.git",
            "grace@example.org",
            "+refs/heads/*:refs/remotes/origin/*",
        ],
        True,
        False,
    )


def test_a_failed_call_raises_when_asked(tmp_path):
    # Arrange
    # Act
    # Assert
    with pytest.raises(subprocess.CalledProcessError):
        project_git.run(["git", "log"], cwd=tmp_path, check=True, capture_output=True)


@pytest.mark.parametrize("command", ["submodule", "worktree", "difftool"])
def test_commands_without_a_use_here_are_refused(make_project, command):
    # Arrange
    folder = make_project()
    # Act
    answer = hub(folder, command)
    # Assert
    assert answer.returncode == 128


def test_a_running_git_can_be_talked_to(make_project):
    # Arrange
    folder = make_project()
    # Act
    with project_git.started(
        ["cat-file", "--batch-check"],
        cwd=folder,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as process:
        out, _ = process.communicate(b"HEAD\n", timeout=20)
    # Assert
    assert out.split()[1] == b"commit"


def test_a_sparse_checkout_reads_as_unchanged(make_project):
    """The Writer's workspace is one: without its setting its files look deleted."""
    # Arrange
    folder = make_project()
    (folder / "large").mkdir()
    (folder / "large/b.txt").write_text("two\n")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "second")
    git(folder, "sparse-checkout", "set", "--cone", "small")
    # Act
    answer = hub(folder, "status", "--porcelain")
    # Assert
    assert ((folder / "large").exists(), answer.stdout) == (False, "")


# EOF
