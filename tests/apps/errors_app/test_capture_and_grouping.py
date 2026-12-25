"""Capture and fingerprint grouping through the real handler and real models."""

from __future__ import annotations

import logging

import pytest
from django.test import RequestFactory

from .conftest import fake_user, raise_and_log

pytestmark = pytest.mark.django_db


def _groups():
    from apps.infra.errors_app.models import ErrorGroup

    return list(ErrorGroup.objects.order_by("pk"))


def _fail_lookup(project_id: int):
    raise LookupError(f"project {project_id} not found in '/data/p{project_id}'")


def _fail_other():
    raise KeyError("missing")


def _log_lookup(logger, project_id):
    try:
        _fail_lookup(project_id)
    except LookupError:
        logger.exception("lookup failed")


# ---------------------------------------------------------------- capture


def test_an_exception_logged_at_error_becomes_one_group(capture):
    # Arrange
    # Act
    raise_and_log(capture, ValueError("boom"))
    # Assert
    (group,) = _groups()
    assert (group.exc_type, group.count, group.title) == (
        "ValueError",
        1,
        "ValueError: boom",
    )


def test_the_group_keeps_a_sample_with_the_stack_trace(capture):
    # Arrange
    # Act
    raise_and_log(capture, ValueError("boom"))
    # Assert
    (group,) = _groups()
    (event,) = group.events.all()
    assert "Traceback" in event.stacktrace and "ValueError: boom" in event.stacktrace


def test_a_plain_error_log_without_exception_is_captured(capture):
    # Arrange
    # Act
    capture.error("Template clone returned falsy")
    # Assert
    (group,) = _groups()
    assert group.title == "Template clone returned falsy"


def test_warnings_are_not_captured(capture):
    # Arrange
    # Act
    capture.warning("Base container NOT FOUND")
    # Assert
    assert _groups() == []


def test_a_request_error_records_method_path_user_id_and_app(capture):
    # Arrange
    from apps.infra.errors_app.context import reset_request, set_request

    request = RequestFactory().post("/writer/compile/?token=abc")
    request.user = fake_user(42)
    token = set_request(request)
    # Act
    try:
        raise_and_log(capture, RuntimeError("compile crashed"))
    finally:
        reset_request(token)
    # Assert
    (group,) = _groups()
    event = group.events.get()
    assert (event.request_method, event.request_path, event.user_id, event.app) == (
        "POST",
        "/writer/compile/",
        42,
        "writer",
    )


def test_the_user_is_stored_by_id_and_counted_once(capture):
    # Arrange
    from apps.infra.errors_app.context import reset_request, set_request

    # Act
    for uid in (7, 7, 8):
        request = RequestFactory().get("/x/")
        request.user = fake_user(uid)
        token = set_request(request)
        try:
            raise_and_log(capture, RuntimeError("same bug"))
        finally:
            reset_request(token)
    # Assert
    (group,) = _groups()
    assert (group.count, group.user_count) == (3, 2)


def test_an_unresolved_lazy_user_is_not_evaluated(capture):
    """Evaluating request.user could query inside a broken transaction."""
    # Arrange
    from django.utils.functional import SimpleLazyObject

    from apps.infra.errors_app.context import reset_request, set_request

    evaluated = []
    request = RequestFactory().get("/x/")
    request.user = SimpleLazyObject(lambda: evaluated.append(1) or fake_user(1))
    token = set_request(request)
    # Act
    try:
        raise_and_log(capture, RuntimeError("boom"))
    finally:
        reset_request(token)
    # Assert
    assert evaluated == [] and _groups()[0].events.get().user_id is None


def test_django_request_records_carry_their_request(capture):
    # Arrange
    request = RequestFactory().get("/scholar/search/")
    # Act
    try:
        raise OSError("disk full")
    except OSError:
        capture.error(
            "Internal Server Error: %s",
            request.path,
            exc_info=True,
            extra={"request": request},
        )
    # Assert
    assert _groups()[0].events.get().request_path == "/scholar/search/"


class _Unprintable:
    """A log message whose rendering itself raises."""

    def __str__(self):
        raise RuntimeError("cannot render")


def test_the_handler_never_raises_into_the_caller(store_settings):
    # Arrange
    from apps.infra.errors_app.handler import ErrorStoreHandler

    record = logging.LogRecord(
        "tests.errors_app.never_raises",
        logging.ERROR,
        __file__,
        1,
        _Unprintable(),
        (),
        None,
    )
    handler = ErrorStoreHandler(synchronous=True, enabled=True)
    # Act
    handler.handle(record)
    # Assert
    assert _groups() == []


def test_the_master_switch_turns_capture_off(store_settings):
    # Arrange
    from apps.infra.errors_app.handler import ErrorStoreHandler

    store_settings.ERRORS_STORE_ENABLED = False
    logger = logging.getLogger("tests.errors_app.switched_off")
    logger.propagate = False
    handler = ErrorStoreHandler(synchronous=True)
    logger.addHandler(handler)
    # Act
    try:
        logger.error("must not be stored")
    finally:
        logger.removeHandler(handler)
    # Assert
    assert _groups() == []


@pytest.mark.django_db(transaction=True)
def test_the_writer_thread_stores_events_off_the_callers_thread(store_settings):
    # Arrange
    import time

    from apps.infra.errors_app.handler import ErrorStoreHandler
    from apps.infra.errors_app.models import ErrorGroup

    logger = logging.getLogger("tests.errors_app.threaded")
    logger.propagate = False
    handler = ErrorStoreHandler(synchronous=False, enabled=True)
    logger.addHandler(handler)
    # Act
    try:
        logger.error("written by the background writer")
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not ErrorGroup.objects.exists():
            time.sleep(0.1)
    finally:
        logger.removeHandler(handler)
    # Assert
    assert ErrorGroup.objects.filter(title="written by the background writer").exists()


# ---------------------------------------------------------------- grouping


def test_one_bug_with_changing_ids_is_one_group(capture):
    # Arrange
    # Act
    for project_id in (17, 42, 1001):
        _log_lookup(capture, project_id)
    # Assert
    (group,) = _groups()
    assert group.count == 3


def test_a_different_exception_type_is_a_different_group(capture):
    # Arrange
    _log_lookup(capture, 1)
    # Act
    try:
        _fail_other()
    except KeyError:
        capture.exception("lookup failed")
    # Assert
    assert len(_groups()) == 2


def test_the_same_message_from_different_code_is_a_different_group(capture):
    # Arrange
    def first():
        raise ValueError("bad value")

    def second():
        raise ValueError("bad value")

    # Act
    for fn in (first, second):
        try:
            fn()
        except ValueError:
            capture.exception("x")
    # Assert
    assert len(_groups()) == 2


def test_first_and_last_seen_bracket_the_occurrences(capture):
    # Arrange
    _log_lookup(capture, 1)
    # Act
    _log_lookup(capture, 2)
    # Assert
    (group,) = _groups()
    assert group.first_seen <= group.last_seen


def test_normalisation_folds_ids_numbers_quotes_and_paths():
    # Arrange
    from apps.infra.errors_app.fingerprint import normalize_message

    # Act
    a = normalize_message("project 17 at '/data/a' uuid 3f2a9c1e-1234-5678")
    b = normalize_message("project 9 at '/data/zz' uuid 0badf00d-9999-0000")
    # Assert
    assert a == b


def test_line_numbers_are_not_part_of_the_fingerprint():
    # Arrange
    from apps.infra.errors_app.fingerprint import top_frames

    # Act
    frames = top_frames([("/app/apps/infra/x/views.py", "index")])
    # Assert
    assert frames == ["apps.infra.x.views:index"]
