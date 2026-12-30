"""The charts of the usage page are drawn one after the other (figrecipe's turn)."""

import threading

import pytest
from figrecipe._host._turn import LOCK

from apps.infra.llm_app.services import _usage_charts as charts

DRAWERS = {
    "cost": lambda: charts.generate_cost_chart([]),
    "tokens": lambda: charts.generate_tokens_chart([]),
    "models": lambda: charts.generate_model_breakdown_chart([]),
    "empty": charts.empty_chart,
}


@pytest.mark.parametrize("name", DRAWERS)
def test_a_chart_waits_while_another_figure_is_drawn(name):
    # Arrange
    done = threading.Event()
    drawer = threading.Thread(target=lambda: (DRAWERS[name](), done.set()))
    LOCK.acquire()
    # Act
    try:
        drawer.start()
        early = done.wait(1.5)
    finally:
        LOCK.release()
        drawer.join(60)
    # Assert
    assert (early, done.is_set()) == (False, True)


@pytest.mark.parametrize("name", DRAWERS)
def test_a_chart_is_a_picture(name):
    # Arrange
    # Act
    picture = DRAWERS[name]()
    # Assert
    assert picture.startswith(b"\x89PNG")
