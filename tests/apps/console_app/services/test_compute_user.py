"""SLURM jobs are submitted as the hub user and see only that user's data."""

import pytest

from apps.workspace.console_app.services.compute_user import (
    as_compute_user,
    compute_home,
    foreign_user_data_binds,
    instance_bind_sources,
    is_within,
    job_scratch_dir,
    provision_commands,
    with_sbatch_identity,
)
from apps.workspace.console_app.services.slurm.tags import SlurmTags
from apps.workspace.console_app.views.terminal._command_builder import (
    build_instance_start_script_cmd,
    build_sbatch_cmd,
)


def _sbatch(as_root=True):
    return build_sbatch_cmd(
        instance_name="scitex-alice",
        script_path="/app/data/.cache/alloc-scripts/s.sh",
        username="alice",
        project_slug="demo",
        uid=20001,
        gid=20001,
        as_root=as_root,
        tags=SlurmTags.for_project(7),
    )


def _instance_script(username="alice", uid=20001):
    home = compute_home(uid)
    return build_instance_start_script_cmd(
        container_path="/opt/scitex/singularity/current-sandbox",
        username=username,
        host_user_dir=home,
        host_project_dir=home / "proj" / "demo",
        project_slug="demo",
        instance_name=f"scitex-{username}",
        scratch_dir=job_scratch_dir(username, "0123abcd-ffff"),
    )


class TestSbatchArgv:
    def test_root_broker_passes_uid_and_gid(self):
        # Arrange
        expected = {"--uid=20001", "--gid=20001"}
        # Act
        argv = _sbatch(as_root=True)
        # Assert
        assert expected <= set(argv)

    def test_targets_the_compute_partition(self):
        # Arrange
        expected = "--partition=compute"
        # Act
        argv = _sbatch()
        # Assert
        assert expected in argv

    def test_non_root_broker_omits_uid(self):
        # Arrange
        cmd = ["sbatch", "--parsable", "job.sh"]
        # Act
        argv = with_sbatch_identity(cmd, 20001, 20001, as_root=False)
        # Assert
        assert argv == cmd

    def test_identity_flags_follow_sbatch_directly(self):
        # Arrange
        cmd = ["sbatch", "--parsable", "job.sh"]
        # Act
        argv = with_sbatch_identity(cmd, 20001, 20002, as_root=True)
        # Assert
        assert argv[:3] == ["sbatch", "--uid=20001", "--gid=20002"]


class TestTerminalJobName:
    def test_the_job_is_named_as_the_broker_finds_it(self):
        # Arrange
        from apps.workspace.console_app.services.terminal_broker.slurm_health import (
            terminal_job_name,
        )

        expected = f"--job-name={terminal_job_name('alice')}"
        # Act
        names = [a for a in _sbatch() if a.startswith("--job-name")]
        # Assert
        assert names == [expected]


class TestInstanceBinds:
    def test_only_the_users_home_and_job_scratch_are_bound(self):
        # Arrange
        home = compute_home(20001)
        scratch = job_scratch_dir("alice", "0123abcd-ffff")
        # Act
        outside_home = {
            src
            for src in instance_bind_sources(_instance_script("alice"))
            if not is_within(src, home)
        }
        # Assert
        assert outside_home == {
            str(scratch / name) for name in ("scratch", "tmp", "var_tmp")
        }

    def test_home_is_keyed_by_the_compute_account_not_the_username(self):
        # Arrange
        script = _instance_script("alice", 20001)
        # Act
        sources = instance_bind_sources(script)
        # Assert
        assert "/storage/cool/users/scitex-u20001" in sources

    @pytest.mark.parametrize("uid", [0, 1000, 19999, -1, True, "20001"])
    def test_a_home_is_never_derived_for_a_non_compute_uid(self, uid):
        # Arrange
        derive = compute_home
        # Act
        with pytest.raises(ValueError) as info:
            derive(uid)
        # Assert
        assert "not a hub compute uid" in str(info.value)

    def test_another_users_home_is_flagged(self):
        # Arrange
        script = (
            "apptainer instance start --home /storage/cool/users/scitex-u20001:/home/alice "
            "--bind /storage/cool/users/scitex-u20002/proj/x:/home/alice/proj/x:rw img inst"
        )
        # Act
        foreign = foreign_user_data_binds(script, 20001)
        # Assert
        assert foreign == ["/storage/cool/users/scitex-u20002/proj/x"]

    def test_scratch_is_created_private_before_the_instance(self):
        # Arrange
        script = _instance_script("alice")
        # Act
        mkdir_at = script.find("mkdir -m 700")
        # Assert
        assert 0 <= mkdir_at < script.find("apptainer instance start")


class TestOwnBindDirs:
    def test_the_project_dir_is_created_before_the_instance_starts(self):
        # Arrange
        from pathlib import Path

        from apps.workspace.console_app.services.compute_user import (
            wrap_script_with_dirs,
        )

        project = Path("/storage/cool/users/scitex-u20001/proj/demo")
        # Act
        script = wrap_script_with_dirs(_instance_script("alice"), [project])
        # Assert
        assert 0 <= script.find(f"mkdir -p -m 700 -- {project}") < script.find(
            "apptainer instance start"
        )


class TestOwnHome:
    def test_home_is_the_private_compute_home_before_the_instance_starts(self):
        # Arrange
        from apps.workspace.console_app.services.compute_user import (
            wrap_script_with_dirs,
        )

        home = compute_home(20001)
        # Act
        script = wrap_script_with_dirs(_instance_script("alice"), [], home=home)
        # Assert
        assert 0 <= script.find(f"export HOME={home}") < script.find(
            "apptainer instance start"
        )


class TestDotfilesOfTheOwnHome:
    """The private home leads to ``~/proj/dotfiles``. Real bash runs the lines."""

    @staticmethod
    def _run(home):
        import subprocess

        from apps.workspace.console_app.services.compute_user import (
            wrap_script_with_dirs,
        )

        script = wrap_script_with_dirs("#!/bin/bash\nset -e\necho started\n", [], home)
        return subprocess.run(
            ["/bin/bash", "-c", script], capture_output=True, text=True, check=False
        )

    def test_a_terminal_reads_the_bashrc_of_the_projects_folder(self, tmp_path):
        # Arrange
        (tmp_path / "proj/dotfiles").mkdir(parents=True)
        (tmp_path / "proj/dotfiles/bashrc").write_text("export MINE=1\n")
        # Act
        self._run(tmp_path)
        # Assert
        assert (tmp_path / ".bashrc").read_text() == "export MINE=1\n"

    def test_a_file_that_is_there_stays(self, tmp_path):
        # Arrange
        (tmp_path / ".bashrc").write_text("mine\n")
        # Act
        self._run(tmp_path)
        # Assert
        assert (tmp_path / ".bashrc").read_text() == "mine\n"

    def test_a_link_that_cannot_be_made_does_not_stop_the_start(self, tmp_path):
        # Arrange
        nowhere = tmp_path / "missing"
        # Act
        ran = self._run(nowhere)
        # Assert
        assert ran.stdout == "started\n"


class TestShellDrop:
    def test_the_srun_step_itself_runs_as_the_user(self):
        # Arrange
        cmd = ["srun", "--pty", "--overlap", "--jobid=7", "apptainer", "exec", "x"]
        # Act
        argv = as_compute_user(cmd, 20001, 20001)
        # Assert
        assert argv[:5] == [
            "setpriv", "--reuid=20001", "--regid=20001", "--clear-groups", "srun",
        ]  # fmt: skip


class TestShellHome:
    def test_the_step_uses_the_private_home_not_the_brokers(self):
        # Arrange
        cmd = ["srun", "--overlap", "--jobid=7", "apptainer", "exec", "x"]
        home = compute_home(20001)
        # Act
        argv = as_compute_user(cmd, 20001, 20001, home)
        # Assert
        assert argv[4:8] == ["env", f"HOME={home}", "srun", f"--chdir={home}"]


class TestProvisionCommands:
    def test_one_account_script_per_node_plus_the_home(self):
        # Arrange
        nodes = ["compute-01", "compute-02", "compute-03", "compute-04"]
        # Act
        cmds = provision_commands("alice", 20001, 20001, nodes)
        # Assert
        assert [c[1] for c in cmds] == [*nodes, "compute-01"]

    def test_the_account_is_locked_down(self):
        # Arrange
        nodes = ["compute-02"]
        # Act
        node_script = provision_commands("alice", 20007, 20007, nodes)[0][2]
        # Assert
        assert (
            "useradd --system -u 20007 -g 20007 -M -d /nonexistent -s /usr/sbin/nologin"
            in node_script
            and "passwd -l scitex-u20007" in node_script
            and "/bin/bash" not in node_script
        )

    def test_no_slurm_association_and_no_admin_rights(self):
        # Arrange
        cmds = provision_commands("alice", 20001, 20001, ["compute-01"])
        # Act
        text = " ".join(c[2] for c in cmds)
        # Assert
        assert "sacctmgr" not in text and "sudoers" not in text

    def test_the_home_is_private_to_the_uid(self):
        # Arrange
        cmds = provision_commands("alice", 20001, 20001, ["compute-01"])
        # Act
        home_script = cmds[-1][2]
        # Assert
        assert home_script == (
            "sudo install -d -m 700 -o 20001 -g 20001 /storage/cool/users/scitex-u20001"
        )

    def test_gid_must_equal_uid(self):
        # Arrange
        uid, gid = 20001, 20002
        # Act
        with pytest.raises(ValueError) as info:
            provision_commands("alice", uid, gid, ["compute-01"])
        # Assert
        assert "gid must equal" in str(info.value)

    @pytest.mark.parametrize(
        "getent_passwd, expected_rc",
        [
            ("intruder:x:20001:20001::/home/intruder:/bin/bash", 3),
            ("scitex-u20001:x:20001:20001:scitex-hub compute uid (mallory):/nonexistent:/usr/sbin/nologin", 3),
        ],
    )
    def test_a_uid_held_by_anyone_else_stops_the_script(
        self, tmp_path, getent_passwd, expected_rc
    ):
        # Arrange: real bash runs the node script; getent and sudo are scratch
        # programs on PATH (sudo records instead of acting).
        import subprocess

        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        (bin_dir / "getent").write_text(
            "#!/bin/bash\n"
            f"[ \"$1\" = passwd ] && echo '{getent_passwd}'\n"
            "exit 0\n"
        )
        (bin_dir / "sudo").write_text(f"#!/bin/bash\necho \"$*\" >> {tmp_path}/sudo.log\n")
        for f in bin_dir.iterdir():
            f.chmod(0o755)
        script = provision_commands("alice", 20001, 20001, ["n1"])[0][2]
        # Act
        result = subprocess.run(
            ["bash", "-c", script],
            env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
            capture_output=True,
            text=True,
        )
        # Assert
        assert result.returncode == expected_rc and not (tmp_path / "sudo.log").exists()

    def test_a_free_uid_is_created_with_the_binding_recorded(self, tmp_path):
        # Arrange
        import subprocess

        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        (bin_dir / "getent").write_text("#!/bin/bash\nexit 2\n")
        (bin_dir / "sudo").write_text(f"#!/bin/bash\necho \"$*\" >> {tmp_path}/sudo.log\n")
        for f in bin_dir.iterdir():
            f.chmod(0o755)
        script = provision_commands("alice", 20001, 20001, ["n1"])[0][2]
        # Act
        subprocess.run(["bash", "-c", script], env={"PATH": f"{bin_dir}:/usr/bin:/bin"}, check=True)
        # Assert
        assert (tmp_path / "sudo.log").read_text().splitlines() == [
            "groupadd --system -g 20001 scitex-u20001",
            "useradd --system -u 20001 -g 20001 -M -d /nonexistent -s /usr/sbin/nologin "
            "-c scitex-hub compute uid (alice) scitex-u20001",
            "passwd -l scitex-u20001",
        ]
