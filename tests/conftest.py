#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# Timestamp: 2025-11-30
# File: /home/ywatanabe/proj/scitex-hub/tests/conftest.py

"""
Pytest configuration and shared fixtures for SciTeX test suite.

Provides:
- Django setup
- Test user credentials
- Database fixtures
- Common utilities

Coverage of child Python processes is set in pyproject.toml (coverage's own
``patch = ["subprocess"]``). Nothing here writes into site-packages or changes
the COVERAGE_* variables.
"""

import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest
from dotenv import load_dotenv

# Project root
PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
# THIS checkout's src/ wins over any globally installed scitex_hub (the
# editable .pth points at the primary clone) — a worktree must test its
# own source, not another checkout's.
sys.path.insert(0, str(PROJECT_ROOT / "src"))

# Ensure log directory exists. Mirrors config.settings.settings_shared:
# LOG_DIR defaults to GITIGNORED/logs/ so PS-102 (no top-level forbidden
# dirs) stays clean — operators can override with SCITEX_HUB_LOG_DIR.
_log_dir = os.environ.get("SCITEX_HUB_LOG_DIR") or (
    PROJECT_ROOT / "GITIGNORED" / "logs"
)
Path(_log_dir).mkdir(parents=True, exist_ok=True)

# Django settings
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.settings_dev")
os.environ["DJANGO_LOG_LEVEL"] = "ERROR"
# The hub error store (apps/infra/errors_app) stays OFF for the suite: tests
# log expected errors, and its asynchronous writer would commit them outside
# each test's rolled-back transaction, leaking rows between tests. The
# error-store tests build their own handler with enabled=True.
os.environ["SCITEX_HUB_ERRORS_STORE_ENABLED"] = "0"
# The pane's container tools (on by default) stay OFF for the suite: with a
# project selected and no catalogue cached, any pane turn would start listing
# them in a real Apptainer container from a background thread. Their tests
# switch them on with override_settings; the default is tested in a fresh
# interpreter (tests/apps/llm_app/test_assistant_figure_tools.py).
os.environ["SCITEX_HUB_ASSISTANT_CONTAINER_TOOLS_ENABLED"] = "0"

ENV_FILE = PROJECT_ROOT / "SECRET" / ".env.dev"
if ENV_FILE.exists():
    load_dotenv(ENV_FILE)

# The run's own PostgreSQL (tests/_test_postgres.py): a throwaway server and
# per-run, per-worker database names. Normally already provided by the
# `-p tests._test_postgres` plugin before Django read its settings; called
# again (idempotent) for runs that clear addopts, and after load_dotenv so a
# developer's .env.dev can never point the suite at a shared database.
from tests import _enough_passed, _live_site  # noqa: E402
from tests._test_postgres import (  # noqa: E402
    apply_to_django_settings,
    provide_test_environment,
)
from tests._test_redis import RealServer, refuse_real_servers  # noqa: E402

provide_test_environment()


# Setup Django (handle missing dependencies gracefully)
try:
    import django
    from django.conf import settings

    # Also set on the settings object: pytest-django may have loaded settings
    # before the environment line above ran.
    settings.ERRORS_STORE_ENABLED = False
    # pytest-django may have read DATABASES before the variables were set.
    apply_to_django_settings(settings)
    refuse_real_servers(settings)
    if hasattr(settings, "LOGGING"):
        settings.LOGGING = {
            "version": 1,
            "disable_existing_loggers": False,
            "handlers": {"console": {"class": "logging.StreamHandler"}},
            "root": {"handlers": ["console"], "level": "ERROR"},
        }

    django.setup()
    DJANGO_AVAILABLE = True
except RealServer as e:
    pytest.exit(str(e), returncode=3)
except Exception as e:
    print(f"[conftest] Django setup skipped: {e}")
    DJANGO_AVAILABLE = False


# =============================================================================
# Configuration
# =============================================================================

TEST_USER_USERNAME = os.getenv("SCITEX_HUB_TEST_USER_USERNAME", "test-user")
# No literal default — see tests/develop/test_no_usable_secret_defaults.py.
# These suites are integration tests against a live server and already skip
# when one is unreachable; an empty password fails the login loudly instead of
# silently trying a credential that this public repo advertises.
TEST_USER_PASSWORD = os.getenv("SCITEX_HUB_TEST_USER_PASSWORD", "")


# =============================================================================
# Session-scoped fixtures
# =============================================================================


@pytest.fixture(scope="session")
def base_url():
    """Base URL for the application."""
    return _live_site.required()


@pytest.fixture(scope="session", autouse=True)
def _verify_url():
    """In place of the fixture of pytest-base-url with this name.

    That one runs before every test and asks for ``base_url``, which skips a
    test when no site is named: the whole suite was skipped, and green.
    """


@pytest.fixture(scope="session")
def compiled_catalogs():
    """Compile repository catalogs before a test asserts translated rendering."""
    script = PROJECT_ROOT / "scripts" / "i18n" / "compile_catalogs.py"
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    from django.utils.translation import trans_real

    trans_real._translations.clear()
    yield


@pytest.fixture(scope="session")
def test_credentials():
    """Test user credentials."""
    return {
        "username": TEST_USER_USERNAME,
        "password": TEST_USER_PASSWORD,
    }


# =============================================================================
# Function-scoped fixtures
# =============================================================================


@pytest.fixture
def timestamp():
    """Generate unique timestamp for test data."""
    return int(time.time() * 1000)


@pytest.fixture
def unique_username(timestamp):
    """Generate unique username for test."""
    return f"test_user_{timestamp}"


@pytest.fixture
def unique_email(timestamp):
    """Generate unique email for test."""
    return f"test_{timestamp}@example.com"


@pytest.fixture
def new_user_data(unique_username, unique_email):
    """Generate data for creating a new test user."""
    return {
        "username": unique_username,
        "email": unique_email,
        "password": "TestPassword123!",
        "password_confirm": "TestPassword123!",
    }


# =============================================================================
# Database fixtures
# =============================================================================


@pytest.fixture
def django_user_model():
    """Get Django User model."""
    if not DJANGO_AVAILABLE:
        pytest.skip("Django not available")
    from django.contrib.auth import get_user_model

    return get_user_model()


@pytest.fixture(autouse=True)
def _auth_guards_per_test(request):
    """Failed sign-in counters get a namespace per test.

    Failures in one test never lock out a sign-in in another; the throttle
    itself stays active in every test.
    """
    if not DJANGO_AVAILABLE:
        yield
        return
    from django.conf import settings
    from django.test import override_settings

    overrides = {
        "LOGIN_THROTTLE": {
            **getattr(settings, "LOGIN_THROTTLE", {}),
            "namespace": request.node.nodeid,
        },
        # Tests sign up as somebody@example.com; the check itself is tested in
        # tests/apps/auth_app/test_mail_domain.py.
        "SIGNUP_MAIL_DOMAIN_CHECK": False,
    }
    with override_settings(**overrides):
        yield


@pytest.fixture(autouse=True)
def _reset_active_language():
    """Each test starts in the default language.

    A request through the test client activates its language in this thread
    (LocaleMiddleware) and nothing puts it back, so a test that asked for a
    Japanese page left later tests on the same xdist worker rendering
    gettext() in Japanese ("$19.00 / 月"), depending on scheduling.
    """
    yield
    if DJANGO_AVAILABLE:
        from django.utils import translation

        translation.deactivate()


@pytest.fixture
def create_test_user(django_user_model, new_user_data):
    """Create a test user in the database."""
    user = django_user_model.objects.create_user(
        username=new_user_data["username"],
        email=new_user_data["email"],
        password=new_user_data["password"],
    )
    yield user
    # Cleanup
    try:
        user.delete()
    except Exception:
        pass


# =============================================================================
# Cleanup fixtures
# =============================================================================


@pytest.fixture(scope="session", autouse=True)
def cleanup_test_users():
    """Cleanup test users after all tests complete."""
    yield

    if not DJANGO_AVAILABLE:
        return

    try:
        from django.contrib.auth import get_user_model

        User = get_user_model()
        deleted_count, _ = User.objects.filter(
            username__startswith="test_user_"
        ).delete()
        if deleted_count > 0:
            print(f"\n[Cleanup] Deleted {deleted_count} test user(s)")
    except Exception as e:
        print(f"\n[Cleanup] Skipped (DB not accessible): {e}")


# =============================================================================
# Headless release-gate guard
# =============================================================================
#
# The global ``addopts`` in pyproject.toml no longer carry the Playwright
# browser flags (``--browser``/``--headed``/``--slowmo``/``--video``/
# ``--screenshot``). That keeps the release gate (``pytest tests/ -x``, run by
# the pytest-matrix workflow in headless CI) from trying to launch a *headed*
# browser. But pytest-playwright still launches a (headless) browser whenever
# an E2E test that uses the ``page``/``browser`` fixtures is collected, so a
# plain ``pytest tests/`` would still open a browser at run time.
#
# The "E2E Mobile Tests" workflow (e2e-mobile.yml) drives the browser tests
# explicitly: it clears addopts with ``-o "addopts="`` and passes ``--browser``
# (plus ``--headed=false --screenshot --video``) on the command line. We detect
# that by checking whether ``--browser`` was supplied; when it was, the E2E
# tests run untouched. Otherwise (the headless gate) we skip everything under
# ``tests/e2e/`` and anything marked ``@pytest.mark.e2e``.


# Playwright fixtures that imply a real browser must be launched. Any test
# requesting one of these would call ``BrowserType.launch`` at run time, which
# crashes in the headless release gate where no browser executable is provided.
# pytest-playwright provides ``page``/``browser``/``context``/``browser_context``
# etc.; ``live_server`` (pytest-django) spins up a live HTTP server that these
# browser tests target. Detecting the fixture names lets us catch browser tests
# that live OUTSIDE ``tests/e2e/`` (e.g. ``tests/ui/...``) without having to mark
# every file by hand.
_BROWSER_FIXTURES = frozenset(
    {
        "page",
        "browser",
        "context",
        "browser_context",
        "browser_context_args",
        "browser_type",
        "browser_name",
        "new_context",
        "new_page",
        "live_server",
    }
)


_SERIAL_DIRS = (
    # Modules here share visitor-001 on-disk trees across FILES, so they race
    # under xdist (measured, PR #871: 18 failed + 15 errors, all in this dir).
    os.sep + os.path.join("project_app", "services", "visitor_pool") + os.sep,
)


def _assign_xdist_groups(items):
    """One xdist group per file (== --dist loadfile), except _SERIAL_DIRS,
    which share one group so they run on a single worker."""
    for item in items:
        path = str(getattr(item, "fspath", ""))
        serial = next((d for d in _SERIAL_DIRS if d in path), None)
        item.add_marker(pytest.mark.xdist_group(serial or path))


# =============================================================================
# Signal dispositions are per-process: never let one test change them for the
# rest of its xdist worker
# =============================================================================
#
# A test that left SIGPIPE at SIG_DFL (by building a terminal child env
# in-process) made a later, unrelated socket write kill the whole worker, and
# xdist's replacement of it stalled the job to its timeout (card
# hub-ci-audit-test-70min-timeout-20261206). Restore after every test.

_RESTORED_SIGNALS = tuple(
    getattr(signal, name)
    for name in ("SIGPIPE", "SIGCHLD", "SIGWINCH", "SIGTERM", "SIGINT", "SIGHUP")
    if hasattr(signal, name)
)


@pytest.fixture(autouse=True)
def _restore_signal_dispositions():
    saved = {sig: signal.getsignal(sig) for sig in _RESTORED_SIGNALS}
    yield
    for sig, handler in saved.items():
        if handler is not None and signal.getsignal(sig) != handler:
            signal.signal(sig, handler)


# =============================================================================
# Hang watchdog (opt-in; tests/hang_watchdog.py says why)
# =============================================================================


def _import_litellm_once():
    """Import LiteLLM at session start so a broken import fails the run.

    A first ``import litellm`` that raises part-way leaves ``litellm._logging``
    behind; later tests then fail with an unrelated-looking AttributeError
    from LiteLLM's log filter, and the real error is never shown
    (apps/infra/llm_app/litellm_import.py). Importing here, once per process
    (xdist workers run this hook too), surfaces the real exception with its
    traceback before any test runs. Environments without LiteLLM installed
    (jobs that install only the dev extra) are left alone.
    """
    import importlib.util

    if importlib.util.find_spec("litellm") is None:
        return
    from apps.infra.llm_app.litellm_import import import_litellm

    import_litellm()


def pytest_configure(config):
    from tests.hang_watchdog import start_hang_watchdog

    start_hang_watchdog()
    _import_litellm_once()
    # Tests make their projects in temporary folders (config.data_roots).
    from django.conf import settings

    settings.PROJECTS_ALSO_IN = (tempfile.gettempdir(),)
    if not hasattr(config, "workerinput"):
        # Once, before any worker reads a language. Git holds no compiled
        # catalogs, and a process that reads one too early shows English for
        # good, in whichever tests it happens to run.
        subprocess.run(
            [sys.executable, str(PROJECT_ROOT / "scripts/i18n/compile_catalogs.py")],
            cwd=PROJECT_ROOT,
            stdout=subprocess.DEVNULL,
            check=True,
        )


def pytest_sessionfinish(session):
    """Fail a run in which fewer tests passed than its caller expects."""
    if hasattr(session.config, "workerinput"):
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    passed = len(reporter.stats.get("passed", ())) if reporter else 0
    if missing := _enough_passed.complaint(passed):
        print(f"\n{missing}", file=sys.stderr, flush=True)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def browser_fixtures_of(item) -> set:
    """The browser fixtures a test really uses.

    ``fixturenames`` also holds the test's own parameters, and pytest makes a
    stand-in fixture for each of them. Tests with a parameter called ``page`` or
    ``context`` were skipped for that, without a word. A stand-in is a function
    of pytest itself; a real fixture is one of a plugin or of a conftest.

    A name that can be neither shown to be a fixture nor a parameter stops the
    run: a test that is skipped by mistake looks exactly like one that passed.
    """
    found = set()
    for name in _BROWSER_FIXTURES.intersection(getattr(item, "fixturenames", ())):
        info = getattr(item, "_fixtureinfo", None)
        definitions = getattr(info, "name2fixturedefs", {}).get(name)
        if not definitions:
            raise pytest.UsageError(
                f"{item.nodeid}: is {name!r} a browser fixture or a parameter? "
                "Rename the parameter, or teach browser_fixtures_of() in "
                "tests/conftest.py to tell them apart."
            )
        if not definitions[-1].func.__module__.startswith("_pytest."):
            found.add(name)
    return found


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Skip E2E/browser tests in the headless gate; run them when the
    "E2E Mobile Tests" workflow passes ``--browser`` explicitly.

    A test is treated as a browser test (and skipped in the headless gate) when
    it lives under ``tests/e2e/``, is marked ``@pytest.mark.e2e``, OR requests a
    Playwright/live-server fixture (``page``, ``browser``, ``live_server``, …).
    The fixture check is what keeps a plain ``pytest tests/`` from launching a
    browser for the browser-driven tests under ``tests/ui/``.
    """
    _assign_xdist_groups(items)
    browser_requested = False
    try:
        browser_requested = bool(config.getoption("--browser"))
    except (ValueError, KeyError):
        # pytest-playwright not installed → no --browser option → headless gate.
        browser_requested = False
    if browser_requested:
        return

    skip_e2e = pytest.mark.skip(
        reason="E2E/browser test skipped in headless gate "
        "(run via the 'E2E Mobile Tests' workflow with --browser)"
    )
    e2e_dir = os.sep + "e2e" + os.sep
    for item in items:
        path = str(getattr(item, "fspath", ""))
        uses_browser_fixture = bool(browser_fixtures_of(item))
        if "e2e" in item.keywords or e2e_dir in path or uses_browser_fixture:
            item.add_marker(skip_e2e)
