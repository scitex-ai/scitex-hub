"""A Workspace job's /tmp and compiled Python are on disk, not on the 64 MB tmpfs.

Dev, 2026-12-22: one ``plt_stx_line`` call wrote 67 MB of ``.pyc`` into the
instance's session tmpfs, which ``/tmp`` shares; the next figure calls failed
with ``[Errno 28] No space left on device``.

The generated start script runs for real, in bash, with a small ``apptainer``
program on PATH in place of the real one: ``instance start`` records what the
instance would find, ``instance list`` shows it while ``$FAKE/running``
exists, ``instance stop`` ends it.
"""

import os
import signal
import subprocess
import time
from pathlib import Path

import pytest

from apps.workspace.console_app.services.apptainer_runner import allocation_cmd
from apps.workspace.console_app.services.compute_user import instance_bind_sources
from apps.workspace.console_app.services.terminal_broker.shell import Shell
from apps.workspace.console_app.views.terminal._command_builder import (
    build_instance_start_script_cmd,
)

PREFIX = "/scratch/.pycache"
FAKE_APPTAINER = r"""#!/bin/bash
echo "$*" >> "$FAKE/calls"
case "$1 $2" in
"instance start")
    ls "$ROOT" > "$FAKE/seen"
    stat -c '%n %a' "$JOB" "$JOB"/* > "$FAKE/modes"
    readlink "$JOB/scratch/.pycache" > "$FAKE/link"
    mkdir -p "$JOB/tmp/locked" && touch "$JOB/tmp/locked/f" && chmod 500 "$JOB/tmp/locked"
    [ -z "$STAY" ] || touch "$FAKE/running"
    touch "$FAKE/started" ;;
"instance list") [ ! -e "$FAKE/running" ] || echo scitex-alice ;;
"instance stop") rm -f "$FAKE/running" ;;
esac
exit 0
"""


class Job:
    """One Workspace job of alice on this node, its script run by bash."""

    def __init__(self, base: Path, tag="0123abcdffff", image="sandbox-1"):
        self.root, self.home = base / "node-tmp", base / "home"
        self.fake = base / f"fake-{tag}"
        self.dir = self.root / f"scitex-alice-{tag}"
        self.pycache = self.home / ".cache" / "scitex" / "pycache"
        for folder in (self.root, self.home, self.fake, base / "images" / image):
            folder.mkdir(parents=True, exist_ok=True)
        self.current = base / "images" / "current-sandbox"
        self.current.unlink(missing_ok=True)
        self.current.symlink_to(image)
        program = self.fake / "apptainer"
        program.write_text(FAKE_APPTAINER)
        program.chmod(0o755)
        self.script = build_instance_start_script_cmd(
            container_path=str(self.current),
            username="alice",
            host_user_dir=self.home,
            host_project_dir=self.home / "proj" / "demo",
            project_slug="demo",
            instance_name="scitex-alice",
            scratch_dir=self.dir,
        )

    def popen(self, stay=""):
        env = {
            "PATH": f"{self.fake}:/usr/bin:/bin",
            "HOME": str(self.home),
            "FAKE": str(self.fake),
            "ROOT": str(self.root),
            "JOB": str(self.dir),
            "STAY": stay,
        }
        return subprocess.Popen(
            ["bash", "-c", self.script],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

    def run(self) -> int:
        return self.popen().wait(timeout=30)

    def noted(self, name: str) -> str:
        return (self.fake / name).read_text()

    def mode(self, folder: str = "") -> str:
        path = str(self.dir / folder) if folder else str(self.dir)
        modes = dict(line.rsplit(" ", 1) for line in self.noted("modes").splitlines())
        return modes[path]


def _eventually(check, seconds=10.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def job(tmp_path):
    return Job(tmp_path)


def _leftover(job: Job, pid: int) -> Path:
    """The directory of an earlier job of alice whose script had *pid*."""
    old = job.root / "scitex-alice-aaaaaaaaaaaa"
    (old / "tmp").mkdir(parents=True)
    (old / "owner").write_text(f"{os.uname().nodename} {pid}\n")
    return old


def _dead_pid() -> int:
    done = subprocess.Popen(["true"])
    done.wait()
    return done.pid


# --- /tmp and /var/tmp ------------------------------------------------------


@pytest.mark.parametrize("target", ["/tmp", "/var/tmp", "/scratch"])
def test_the_instance_has_the_folder_on_disk_in_the_jobs_directory(job, target):
    # Arrange
    ending = f":{target}:rw"
    # Act
    sources = [
        word[: -len(ending)] for word in job.script.split() if word.endswith(ending)
    ]
    # Assert
    assert [Path(s).parent for s in sources] == [job.dir]


def test_the_bind_check_still_sees_every_folder(job):
    # Arrange
    folders = {str(job.dir / n) for n in ("scratch", "tmp", "var_tmp")}
    # Act
    sources = instance_bind_sources(job.script)
    # Assert
    assert folders <= set(sources)


def test_the_jobs_directory_is_private(job):
    # Arrange
    job.run()
    # Act
    mode = job.mode()
    # Assert
    assert mode == "700"


@pytest.mark.parametrize("folder", ["tmp", "var_tmp"])
def test_the_temporary_folders_have_the_usual_mode(job, folder):
    # Arrange
    job.run()
    # Act
    mode = job.mode(folder)
    # Assert
    assert mode == "1777"


def test_the_directory_is_removed_when_the_job_ends(job):
    # Arrange
    before = job.run()
    # Act
    left = job.dir.exists()
    # Assert
    assert (before, left) == (0, False)


def test_the_directory_is_removed_when_the_job_is_cancelled(job):
    # Arrange: SLURM signals every process of the job.
    process = job.popen(stay="1")
    _eventually((job.fake / "started").exists)
    # Act
    os.killpg(process.pid, signal.SIGTERM)
    code = process.wait(timeout=30)
    # Assert
    assert (code, job.dir.exists()) == (143, False)


def test_a_cancelled_job_stops_its_instance_before_removing_its_files(job):
    # Arrange
    process = job.popen(stay="1")
    _eventually((job.fake / "started").exists)
    # Act
    os.killpg(process.pid, signal.SIGTERM)
    process.wait(timeout=30)
    # Assert
    assert job.noted("calls").splitlines()[-1].startswith("instance stop")


def test_a_symlink_planted_at_the_directorys_name_stops_the_start(job, tmp_path):
    # Arrange
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    job.dir.symlink_to(elsewhere)
    # Act
    job.run()
    # Assert
    assert not (job.fake / "started").exists()


def test_a_planted_directory_is_not_removed(job):
    # Arrange
    job.dir.mkdir()
    # Act
    job.run()
    # Assert
    assert job.dir.is_dir()


def test_what_a_killed_job_left_is_removed_by_the_next(job):
    # Arrange
    old = _leftover(job, _dead_pid())
    # Act
    job.run()
    # Assert
    assert _eventually(lambda: not old.exists())


def test_the_directory_of_a_job_that_still_runs_is_kept(job):
    # Arrange: this process stands for the other job's script; a second, dead
    # job's directory shows that the removal has run.
    running = _leftover(job, os.getpid())
    dead = job.root / "scitex-alice-bbbbbbbbbbbb"
    dead.mkdir()
    (dead / "owner").write_text(f"{os.uname().nodename} {_dead_pid()}\n")
    # Act
    job.run()
    _eventually(lambda: not dead.exists())
    # Assert
    assert (running.exists(), dead.exists()) == (True, False)


# --- compiled Python --------------------------------------------------------


def test_the_cache_is_the_home_folder_of_the_image_as_the_container_sees_it(job):
    # Arrange
    job.run()
    # Act
    link = job.noted("link").strip()
    # Assert
    assert link == "/home/alice/.cache/scitex/pycache/sandbox-1"


def test_the_cache_folder_exists_in_the_home(job):
    # Arrange
    job.run()
    # Act
    images = [p.name for p in job.pycache.iterdir()]
    # Assert
    assert images == ["sandbox-1"]


def test_the_cache_survives_to_the_next_job(job, tmp_path):
    # Arrange
    job.run()
    (job.pycache / "sandbox-1" / "kept.pyc").write_text("x")
    # Act
    Job(tmp_path, tag="222222222222").run()
    # Assert
    assert (job.pycache / "sandbox-1" / "kept.pyc").exists()


def test_another_image_has_its_own_cache(job, tmp_path):
    # Arrange
    job.run()
    later = Job(tmp_path, tag="222222222222", image="sandbox-2")
    # Act
    later.run()
    # Assert
    assert later.noted("link").strip().endswith("/pycache/sandbox-2")


def _old_caches(job: Job, count: int) -> None:
    for n in range(count):
        cache = job.pycache / f"old-{n}"
        cache.mkdir(parents=True)
        os.utime(cache, (1000 + n, 1000 + n))


def test_only_the_last_used_images_keep_a_cache(job):
    # Arrange
    _old_caches(job, 5)
    # Act
    job.run()
    _eventually(lambda: len(list(job.pycache.iterdir())) <= 3)
    # Assert
    assert {p.name for p in job.pycache.iterdir()} == {"sandbox-1", "old-4", "old-3"}


def test_nothing_is_pruned_through_a_symlink(job, tmp_path):
    # Arrange: the user pointed the cache at folders that are not caches.
    projects = job.home / "proj"
    for n in range(5):
        (projects / f"p{n}").mkdir(parents=True)
    job.pycache.parent.mkdir(parents=True)
    job.pycache.symlink_to(projects)
    # Act
    job.run()
    _eventually(lambda: len(list(projects.glob("p*"))) < 5, seconds=1.0)
    # Assert
    assert len(list(projects.glob("p*"))) == 5


def test_compiled_files_of_an_earlier_jobs_tmp_are_removed(job):
    # Arrange
    gone = job.pycache / "sandbox-1" / "tmp" / "pytest-of-alice"
    gone.mkdir(parents=True)
    # Act
    job.run()
    # Assert
    assert _eventually(lambda: not gone.exists())


# --- every Python of the Workspace is told ----------------------------------


# --- matplotlib's list of fonts ----------------------------------------------


def _font_list(job: Job) -> Path:
    """The list matplotlib keeps in the home, as some earlier job wrote it."""
    fonts = job.home / ".cache" / "matplotlib" / "fontlist-v3.11.0.json"
    fonts.parent.mkdir(parents=True, exist_ok=True)
    fonts.write_text("{}")
    return fonts


def test_a_font_list_of_an_unknown_image_is_dropped(job):
    # Arrange: dev's homes, 2026-12-22, had one from an image without CJK fonts.
    fonts = _font_list(job)
    # Act
    job.run()
    # Assert
    assert not fonts.exists()


def test_the_font_list_of_the_same_image_is_kept(job, tmp_path):
    # Arrange
    job.run()
    fonts = _font_list(job)
    # Act
    Job(tmp_path, tag="222222222222").run()
    # Assert
    assert fonts.exists()


def test_the_font_list_is_dropped_when_the_image_changes(job, tmp_path):
    # Arrange
    job.run()
    fonts = _font_list(job)
    # Act
    Job(tmp_path, tag="222222222222", image="sandbox-2").run()
    # Assert
    assert not fonts.exists()


def test_other_matplotlib_files_are_kept_when_the_image_changes(job):
    # Arrange
    other = _font_list(job).with_name("tex.cache")
    other.write_text("kept")
    # Act
    job.run()
    # Assert
    assert other.exists()


def test_a_home_where_the_font_list_cannot_be_removed_still_starts(job):
    # Arrange: a folder in the list's place.
    _font_list(job).unlink()
    (job.home / ".cache" / "matplotlib" / "fontlist-v3.11.0.json" / "x").mkdir(
        parents=True
    )
    # Act
    job.run()
    # Assert
    assert (job.fake / "started").exists()


def test_a_tool_run_in_the_workspace_uses_the_cache():
    # Arrange
    project = Path("/srv/data/users/alice/proj/lab")
    # Act
    cmd = allocation_cmd("alice", ["python", "-V"], project, "4242")
    # Assert
    assert cmd[cmd.index("--env") + 1] == f"PYTHONPYCACHEPREFIX={PREFIX}"


@pytest.mark.parametrize(
    "name", ["PYTHONPYCACHEPREFIX", "APPTAINERENV_PYTHONPYCACHEPREFIX"]
)
def test_the_users_terminal_uses_the_cache(name):
    # Arrange
    here = os.getcwd()
    shell = Shell(
        shell_id="s", allocation_id="a", username="alice", screen_session="x",
        command=["/bin/true"],
    )  # fmt: skip
    # Act
    try:
        env = shell._prepare_child_env()
    finally:
        os.chdir(here)
    # Assert
    assert env.get(name) == PREFIX


# EOF
