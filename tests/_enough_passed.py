"""A run that skipped the suite is not a green run.

Pytest ends with success when every test was skipped. On 2026-12-25 a run was
green with 21927 tests skipped and none passed. A workflow that runs the whole
suite sets ``SCITEX_HUB_TEST_SUITE_PARTS``: "1" for all of it, "2" when this run
is one of two parts. A run without the variable (a few files) is not counted.
"""

import os

ENV = "SCITEX_HUB_TEST_SUITE_PARTS"

#: Tests the whole suite must pass at least. 20886 passed on 2026-12-25; the
#: room below is for files that go and for tests a machine cannot run, not for a
#: suite that was skipped. Raise it when the suite has grown by a third.
WHOLE_SUITE = 15_000


def complaint(passed: int, environ=os.environ) -> str:
    """Why *passed* is not enough; empty when it is, or when nothing is counted."""
    parts = int(environ.get(ENV, "").strip() or 0)
    if not parts or passed >= (least := WHOLE_SUITE // parts):
        return ""
    return (
        f"Only {passed} tests passed. The suite in {parts} part(s) must pass at "
        f"least {least} here (tests/_enough_passed.py)."
    )


# EOF
