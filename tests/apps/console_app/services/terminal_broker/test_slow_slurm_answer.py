"""A busy machine answers late; that is not "SLURM not responding"."""

from __future__ import annotations

from apps.workspace.console_app.services.terminal_broker.slurm_health import (
    _get_node_state,
)


def test_a_slow_answer_about_the_node_is_waited_for(fake_slurm):
    # Arrange: longer than the 5 s after which it used to give up
    fake_slurm.set(FAKE_SINFO_SECONDS="6")
    # Act
    node, state = _get_node_state()
    # Assert
    assert (node, state) == ("node01", "idle")
