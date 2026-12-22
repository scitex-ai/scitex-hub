"""A Workspace run as the compute uid sees the Hub's own project folder.

Run12 on dev (2026-12-22): the root broker bound the private compute home at
``/home/<user>`` AND took ``<compute home>/proj/<slug>`` as the project, so a
figure a SciTeX tool "saved" at the project's root landed in the compute
home, which the Hub never reads, and a path in a project folder the Hub had
just made (``.scitex/seri/figures``) did not exist there.
"""

from pathlib import Path

from apps.workspace.console_app.services.compute_user import (
    compute_home,
    foreign_user_data_binds,
    instance_bind_sources,
    is_within,
)
from apps.workspace.console_app.services.terminal_broker._alloc_identity import (
    hub_projects_dir,
    instance_script,
    use_compute_paths,
)
from apps.workspace.console_app.services.terminal_broker.allocation import (
    Allocation,
)
from apps.workspace.console_app.views.terminal.config import SLURM_USER_DATA_ROOT

UID = 20001


def _root_alloc(slug="demo"):
    alloc = Allocation(
        username="alice",
        project_slug=slug,
        container_path="/opt/scitex/singularity/current-sandbox",
        host_user_dir=Path(SLURM_USER_DATA_ROOT) / "alice",
        host_project_dir=Path(SLURM_USER_DATA_ROOT) / "alice" / "proj" / slug,
        uid=UID,
        gid=UID,
    )
    use_compute_paths(alloc)
    return alloc


def _bind_targets(script):
    return {
        spec.split(":")[1]: spec.split(":")[0]
        for spec in script.split()
        if spec.count(":") == 2 and spec.endswith(":rw")
    }


class TestComputePaths:
    def test_the_project_is_the_hubs_folder(self):
        # Arrange
        hub_project = Path(SLURM_USER_DATA_ROOT) / "alice" / "proj" / "demo"
        # Act
        alloc = _root_alloc()
        # Assert
        assert alloc.host_project_dir == hub_project

    def test_the_project_is_not_a_copy_in_the_compute_home(self):
        # Arrange
        home = compute_home(UID)
        # Act
        alloc = _root_alloc()
        # Assert
        assert not is_within(str(alloc.host_project_dir), home)

    def test_home_stays_the_private_compute_home(self):
        # Arrange
        home = compute_home(UID)
        # Act
        alloc = _root_alloc()
        # Assert
        assert alloc.host_user_dir == home

    def test_the_projects_folder_is_the_users_own(self):
        # Arrange
        expected = Path(SLURM_USER_DATA_ROOT) / "alice" / "proj"
        # Act
        folder = hub_projects_dir("alice")
        # Assert
        assert folder == expected


class TestInstanceScript:
    def test_every_own_project_is_the_hubs_folder_at_home_proj(self):
        # Arrange
        alloc = _root_alloc()
        # Act
        targets = _bind_targets(instance_script(alloc))
        # Assert
        assert targets["/home/alice/proj"] == str(hub_projects_dir("alice"))

    def test_the_started_project_is_the_hubs_folder(self):
        # Arrange
        alloc = _root_alloc()
        # Act
        targets = _bind_targets(instance_script(alloc))
        # Assert
        assert targets["/home/alice/proj/demo"] == str(
            hub_projects_dir("alice") / "demo"
        )

    def test_no_bind_reaches_another_users_data(self):
        # Arrange
        alloc = _root_alloc()
        # Act
        script = instance_script(alloc)
        # Assert
        assert (
            foreign_user_data_binds(script, UID, "alice", Path(SLURM_USER_DATA_ROOT))
            == []
        )

    def test_only_mount_points_inside_the_compute_home_are_created(self):
        # Arrange
        alloc = _root_alloc()
        # Act
        script = instance_script(alloc)
        made = [
            line.split("-- ", 1)[1]
            for line in script.splitlines()
            if line.startswith("mkdir -p -m 700 -- ")
        ]
        # Assert
        assert made == [str(compute_home(UID) / "proj" / "demo")]

    def test_the_home_is_still_the_compute_home(self):
        # Arrange
        alloc = _root_alloc()
        # Act
        sources = instance_bind_sources(instance_script(alloc))
        # Assert
        assert str(compute_home(UID)) in sources


class TestForeignBinds:
    def test_another_users_hub_folder_is_refused(self):
        # Arrange
        root = Path(SLURM_USER_DATA_ROOT)
        script = (
            f"apptainer instance start --home {compute_home(UID)}:/home/alice "
            f"--bind {root}/bob/proj:/home/alice/proj:rw img inst"
        )
        # Act
        foreign = foreign_user_data_binds(script, UID, "alice", root)
        # Assert
        assert foreign == [f"{root}/bob/proj"]

    def test_a_bind_into_the_users_root_without_a_name_is_refused(self):
        # Arrange
        root = Path(SLURM_USER_DATA_ROOT)
        script = (
            f"apptainer instance start --home {compute_home(UID)}:/home/alice "
            f"--bind {root}:/data:rw img inst"
        )
        # Act
        foreign = foreign_user_data_binds(script, UID, "alice", root)
        # Assert
        assert foreign == [str(root)]
