"""SCITEX_HUB_SLURM_INTERACTIVE_NODELIST pins the terminal allocation's sbatch.

A cluster whose user storage or compute accounts exist on one node only (dev:
compute-03) must keep interactive allocations there, as the JupyterLab helper
does with its ``node``. Pure command building; no mocks.
"""

from apps.workspace.console_app.views.terminal._command_builder import with_nodelist

SBATCH = ["sbatch", "--partition=compute", "script.sh"]


def test_an_empty_nodelist_leaves_the_command_alone():
    # Arrange
    cmd = list(SBATCH)
    # Act
    out = with_nodelist(cmd, "")
    # Assert
    assert out == SBATCH


def test_a_nodelist_goes_right_after_sbatch():
    # Arrange
    cmd = list(SBATCH)
    # Act
    out = with_nodelist(cmd, " scitex-compute-03 ")
    # Assert
    assert out[:2] == ["sbatch", "--nodelist=scitex-compute-03"]


def test_the_script_stays_last():
    # Arrange
    cmd = list(SBATCH)
    # Act
    out = with_nodelist(cmd, "scitex-compute-03")
    # Assert
    assert out[-1] == "script.sh"
