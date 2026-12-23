"""``manage.py migrate_user_data``: a dry-run plan, then a copy and relabel.

Real folders in ``tmp_path`` laid out as the dev host's (``data/users``,
``data/organizations``, ``data/ssh_keys``), real identities in the database.
``--apply`` gives folders to other groups and so runs as root only; as any
other uid it is refused, and the copy itself is checked on its own.
"""

from __future__ import annotations

import io
import os
import stat
import uuid
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.infra.organizations_app.models import Organization
from apps.infra.organizations_app.service_account import service_account_for
from apps.workspace.console_app.models import ComputeIdentity
from apps.workspace.console_app.services import user_data_migration as mig

ROOT = os.geteuid() == 0
User = get_user_model()


def _uid() -> int:
    top = max(ComputeIdentity.objects.values_list("uid", flat=True), default=40000)
    return max(top, 40000) + 1


def _person(data: Path, with_identity: bool = True) -> str:
    name = f"u{uuid.uuid4().hex[:8]}"
    user = User.objects.create_user(name)
    if with_identity:
        uid = _uid()
        ComputeIdentity.objects.create(user=user, username=name, uid=uid, gid=uid)
    (data / "users" / name / "proj" / "demo").mkdir(parents=True)
    (data / "users" / name / "proj" / "demo" / "main.tex").write_text("x")
    return name


def _org(data: Path) -> str:
    org = Organization.objects.create(name="Lab", slug=f"lab{uuid.uuid4().hex[:6]}")
    account = service_account_for(org)
    uid = _uid()
    ComputeIdentity.objects.create(user=account, username=org.slug, uid=uid, gid=uid)
    (data / "organizations" / org.slug / "proj" / "lab").mkdir(parents=True)
    return org.slug


def _data(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    (data / "users").mkdir(parents=True)
    (data / "organizations").mkdir()
    (data / "ssh_keys" / "user_1").mkdir(parents=True)
    return data


def _plan(data: Path, to=None):
    return mig.plan(data / "users", data / "organizations", to)


def _owner(p, name):
    return next(f for f in p.owners if f.name == name)


@pytest.mark.django_db
class TestPlan:
    def test_it_says_how_many_things_start_over_kept_stay_behind(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        for run in ("7/a", "7/b", "9/c"):
            kept = data / "users" / ".start-over" / run
            kept.mkdir(parents=True)
            (kept / "record.json").write_text("{}")
        # Act
        said = [
            [w.partition(" ")[0] for w in _plan(data, to).warnings if "Start over" in w]
            for to in (tmp_path / "new", None)
        ]
        # Assert
        assert said == [["3"], []]

    def test_a_person_with_a_compute_identity_is_planned_for_its_uid(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        name = _person(data)
        # Act
        folder = _owner(_plan(data), name)
        # Assert
        assert folder.uid == ComputeIdentity.objects.get(username=name).uid

    def test_an_organisation_is_planned_for_its_service_accounts_uid(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        slug = _org(data)
        # Act
        folder = _owner(_plan(data), slug)
        # Assert
        assert folder.uid == ComputeIdentity.objects.get(username=slug).uid

    def test_a_person_without_an_identity_gets_no_uid(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        name = _person(data, with_identity=False)
        # Act
        folder = _owner(_plan(data), name)
        # Assert
        assert folder.uid is None

    def test_a_move_copies_every_owner_not_yet_there(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        name = _person(data)
        # Act
        folder = _owner(_plan(data, tmp_path / "new"), name)
        # Assert
        assert (folder.copy, folder.target) == (True, tmp_path / "new" / "users" / name)

    def test_a_move_copies_the_rest_of_the_data_folder(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        # Act
        p = _plan(data, tmp_path / "new")
        # Assert
        assert p.extras == ["ssh_keys"]

    def test_the_plan_reports_a_home_no_compute_uid_can_traverse(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        Path(tmp_path).chmod(0o750)
        try:
            # Act
            p = _plan(data)
        finally:
            Path(tmp_path).chmod(0o755)
        # Assert
        assert any(str(tmp_path.resolve()) in w for w in p.warnings)

    def test_a_dry_run_command_changes_nothing(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        name = _person(data)
        before = stat.S_IMODE(os.stat(data / "users" / name).st_mode)
        # Act
        call_command(
            "migrate_user_data",
            "--users-root", str(data / "users"),
            "--orgs-root", str(data / "organizations"),
            "--to", str(tmp_path / "new"),
            stdout=io.StringIO(),
        )  # fmt: skip
        # Assert
        assert (
            not (tmp_path / "new").exists()
            and stat.S_IMODE(os.stat(data / "users" / name).st_mode) == before
        )

    def test_the_dry_run_says_what_it_would_do(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        name = _person(data)
        out = io.StringIO()
        # Act
        call_command(
            "migrate_user_data",
            "--users-root", str(data / "users"),
            "--orgs-root", str(data / "organizations"),
            stdout=out,
        )  # fmt: skip
        # Assert
        assert f"user {name} (uid " in out.getvalue()


@pytest.mark.django_db
@pytest.mark.skipif(ROOT, reason="the refusal is for a non-root process")
def test_apply_is_refused_without_root(tmp_path):
    # Arrange
    data = _data(tmp_path)
    _person(data)
    # Act
    run = lambda: call_command(  # noqa: E731
        "migrate_user_data",
        "--users-root", str(data / "users"),
        "--orgs-root", str(data / "organizations"),
        "--apply",
        stdout=io.StringIO(),
    )  # fmt: skip
    # Assert
    with pytest.raises(CommandError):
        run()


class TestCopy:
    def _src(self, tmp_path: Path) -> Path:
        src = tmp_path / "src" / "alice"
        (src / "proj").mkdir(parents=True)
        (src / "proj" / "a.txt").write_text("a")
        (src / "proj" / "link").symlink_to("/etc/passwd")
        os.mkfifo(src / "proj" / "pipe")
        return src

    def test_the_files_are_copied(self, tmp_path):
        # Arrange
        src = self._src(tmp_path)
        dst = tmp_path / "dst" / "alice"
        dst.parent.mkdir()
        # Act
        mig._copy_tree(src, dst)
        # Assert
        assert (dst / "proj" / "a.txt").read_text() == "a"

    def test_a_symlink_is_copied_as_a_link(self, tmp_path):
        # Arrange
        src = self._src(tmp_path)
        dst = tmp_path / "dst" / "alice"
        dst.parent.mkdir()
        # Act
        mig._copy_tree(src, dst)
        # Assert
        assert os.readlink(dst / "proj" / "link") == "/etc/passwd"

    def test_a_fifo_is_left_out_and_reported(self, tmp_path):
        # Arrange
        src = self._src(tmp_path)
        dst = tmp_path / "dst" / "alice"
        dst.parent.mkdir()
        # Act
        left_out = mig._copy_tree(src, dst)
        # Assert
        assert left_out == [f"{src / 'proj' / 'pipe'}: not a file"]

    def test_no_partial_copy_is_left_behind(self, tmp_path):
        # Arrange
        src = self._src(tmp_path)
        dst = tmp_path / "dst" / "alice"
        dst.parent.mkdir()
        # Act
        mig._copy_tree(src, dst)
        # Assert
        assert sorted(p.name for p in dst.parent.iterdir()) == ["alice"]


@pytest.mark.django_db
@pytest.mark.skipif(not ROOT, reason="giving folders to compute groups needs root")
class TestApplyAsRoot:
    def test_the_copy_belongs_to_the_compute_group(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        name = _person(data)
        uid = ComputeIdentity.objects.get(username=name).uid
        p = _plan(data, tmp_path / "new")
        # Act
        mig.apply(p, data / "users", data / "organizations", lambda line: None)
        # Assert
        assert os.stat(tmp_path / "new" / "users" / name / "proj").st_gid == uid

    def test_the_new_users_root_is_0711(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        _person(data)
        p = _plan(data, tmp_path / "new")
        # Act
        mig.apply(p, data / "users", data / "organizations", lambda line: None)
        # Assert
        assert stat.S_IMODE(os.stat(tmp_path / "new" / "users").st_mode) == 0o711

    def test_an_existing_target_like_a_docker_mount_point_is_0711(self, tmp_path):
        # Arrange
        data = _data(tmp_path)
        _person(data)
        (tmp_path / "new").mkdir(mode=0o755)
        p = _plan(data, tmp_path / "new")
        # Act
        mig.apply(p, data / "users", data / "organizations", lambda line: None)
        # Assert
        assert stat.S_IMODE(os.stat(tmp_path / "new").st_mode) == 0o711
