"""The hub states the open-review contract it was written for and checks it."""

from __future__ import annotations

from scitex_agentic_journal import open_review as aj

from apps.infra.project_app.services import review_tickets as rt


def test_the_installed_leaf_offers_the_hub_contract():
    # Arrange
    known = (rt.CONTRACT, rt.CONTRACT_BEFORE)
    # Act
    offered = rt.check_contract()
    # Assert
    assert any(aj.is_compatible(version, offered) for version in known)


def test_a_hub_written_for_another_major_would_refuse_to_start():
    # Arrange
    major = int(rt.CONTRACT.split(".")[0])
    refused = False
    # Act
    try:
        aj.check_contract(f"{major + 1}.0")
    except aj.ContractMismatch:
        refused = True
    # Assert
    assert refused


# EOF
