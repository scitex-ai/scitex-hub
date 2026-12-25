"""Scholar API tests start with an empty throttle history.

The Scholar API views are throttled per client IP in the default cache
(e.g. citation_graph.health: HealthCheckThrottle, 10/minute), and the Django
test client and RequestFactory requests all come from 127.0.0.1 as anonymous.
Under pytest-xdist, enough throttled calls on one worker within a minute
pushed unrelated tests to 429 (hub PR #1527, worker gw6:
test_citation_graph_health_contract.py, "assert 429 == 200"). Clearing the
cache around each test keeps every test independent instead of weakening its
status assertions.
"""

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _clear_throttle_cache():
    cache.clear()
    yield
    cache.clear()
