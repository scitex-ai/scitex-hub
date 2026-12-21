"""Tests for apps/infra/public_app/services/build_info.py.

Real files under tmp_path stand in for a checkout; the env is passed as a
mapping, so nothing global is patched.
"""

from __future__ import annotations

import pytest

from apps.infra.public_app.services.build_info import running_commit

SHA_A = "a" * 40
SHA_B = "b" * 40
NO_ENV: dict[str, str] = {}


def _git_dir(root, head: str):
    git = root / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text(head + "\n")
    return git


def test_detached_head_is_the_commit(tmp_path):
    # Arrange
    _git_dir(tmp_path, SHA_A)
    # Act
    result = running_commit(tmp_path, env=NO_ENV)
    # Assert
    assert result == {"commit": SHA_A, "source": "git"}


def test_symbolic_head_reads_loose_ref(tmp_path):
    # Arrange
    git = _git_dir(tmp_path, "ref: refs/heads/develop")
    (git / "refs" / "heads" / "develop").write_text(SHA_B + "\n")
    # Act
    result = running_commit(tmp_path, env=NO_ENV)
    # Assert
    assert result["commit"] == SHA_B


def test_symbolic_head_falls_back_to_packed_refs(tmp_path):
    # Arrange
    git = _git_dir(tmp_path, "ref: refs/heads/develop")
    (git / "packed-refs").write_text(
        "# pack-refs with: peeled fully-peeled sorted\n"
        f"{SHA_A} refs/heads/main\n"
        f"{SHA_B} refs/heads/develop\n"
        f"^{SHA_A}\n"
    )
    # Act
    result = running_commit(tmp_path, env=NO_ENV)
    # Assert
    assert result["commit"] == SHA_B


def test_loose_ref_wins_over_packed_ref(tmp_path):
    # Arrange
    git = _git_dir(tmp_path, "ref: refs/heads/develop")
    (git / "packed-refs").write_text(f"{SHA_A} refs/heads/develop\n")
    (git / "refs" / "heads" / "develop").write_text(SHA_B + "\n")
    # Act
    result = running_commit(tmp_path, env=NO_ENV)
    # Assert
    assert result["commit"] == SHA_B


def test_gitdir_file_of_a_linked_worktree(tmp_path):
    # Arrange
    common = tmp_path / "main" / ".git"
    (common / "refs" / "heads").mkdir(parents=True)
    (common / "refs" / "heads" / "feat").write_text(SHA_A + "\n")
    wt_git = common / "worktrees" / "wt"
    wt_git.mkdir(parents=True)
    (wt_git / "HEAD").write_text("ref: refs/heads/feat\n")
    (wt_git / "commondir").write_text("../..\n")
    checkout = tmp_path / "wt"
    checkout.mkdir()
    (checkout / ".git").write_text(f"gitdir: {wt_git}\n")
    # Act
    result = running_commit(checkout, env=NO_ENV)
    # Assert
    assert result["commit"] == SHA_A


def test_relative_gitdir_file(tmp_path):
    # Arrange
    real = tmp_path / "real-git"
    (real / "refs" / "heads").mkdir(parents=True)
    (real / "HEAD").write_text(SHA_B + "\n")
    checkout = tmp_path / "code"
    checkout.mkdir()
    (checkout / ".git").write_text("gitdir: ../real-git\n")
    # Act
    result = running_commit(checkout, env=NO_ENV)
    # Assert
    assert result["commit"] == SHA_B


def test_env_var_wins_over_git(tmp_path):
    # Arrange
    _git_dir(tmp_path, SHA_A)
    env = {"SCITEX_HUB_COMMIT": SHA_B.upper()}
    # Act
    result = running_commit(tmp_path, env=env)
    # Assert
    assert result == {"commit": SHA_B, "source": "env"}


def test_invalid_env_value_falls_back_to_git(tmp_path):
    # Arrange
    _git_dir(tmp_path, SHA_A)
    env = {"SCITEX_HUB_COMMIT": "not-a-sha"}
    # Act
    result = running_commit(tmp_path, env=env)
    # Assert
    assert result["source"] == "git"


@pytest.mark.parametrize(
    "head",
    ["ref: refs/heads/missing", "garbage", ""],
    ids=["missing-ref", "garbage-head", "empty-head"],
)
def test_unreadable_head_reports_none(tmp_path, head):
    # Arrange
    _git_dir(tmp_path, head)
    # Act
    result = running_commit(tmp_path, env=NO_ENV)
    # Assert
    assert result == {"commit": "", "source": "none"}


def test_no_git_reports_none(tmp_path):
    # Arrange
    base = tmp_path / "no-repo"
    base.mkdir()
    # Act
    result = running_commit(base, env=NO_ENV)
    # Assert
    assert result == {"commit": "", "source": "none"}


def test_symref_loop_reports_none(tmp_path):
    # Arrange
    git = _git_dir(tmp_path, "ref: refs/heads/a")
    (git / "refs" / "heads" / "a").write_text("ref: refs/heads/b\n")
    (git / "refs" / "heads" / "b").write_text("ref: refs/heads/a\n")
    # Act
    result = running_commit(tmp_path, env=NO_ENV)
    # Assert
    assert result["source"] == "none"


def test_default_call_returns_the_startup_value():
    # Arrange
    first = running_commit()
    # Act
    second = running_commit()
    # Assert
    assert first == second


@pytest.mark.django_db
def test_healthz_reports_the_running_commit(client):
    # Arrange
    expected = running_commit()["commit"]
    # Act
    payload = client.get("/healthz/").json()
    # Assert
    assert payload["commit"] == expected
