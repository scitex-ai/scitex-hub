"""
Broker and Direct PTY Spawn — extracted from consumer.py for maintainability.

Provides:
- spawn_via_broker(): spawn PTY through terminal broker (preferred)
- spawn_direct(): spawn PTY directly via pty.fork() (fallback, deprecated)

Both accept a TerminalConsumer instance as their argument.
"""

import asyncio
import os
import pty
import select
import signal

import scitex_logging as slogging

from apps.workspace.console_app.services.console_switch import (
    require_console,
    require_own_account,
)
from apps.workspace.console_app.services.terminal_broker._pipeline_status import (
    PipelineStatus,
)
from apps.workspace.console_app.services.terminal_broker._start_intent import (
    CLOSE_CODE_STOPPED,
    ENVIRONMENT_STOPPED,
)
from apps.workspace.console_app.views.terminal.pty_children import (
    register_pty_child,
)
from config.data_roots import owner_folder

from ._runtime_preflight import TerminalConfigurationError, validate_terminal_host_paths
from .config import USER_DATA_ROOT
from .decline import declined_when_off, send_decline
from .execution import (
    check_slurm_status,
    exec_slurm_shell,
    require_base_container,
    select_container,
)
from .workspace import ensure_workspace

logger = slogging.getLogger(__name__)


async def _send_pipeline_failure(
    consumer, pipeline: PipelineStatus, *, expected: bool = False
) -> None:
    """Send pipeline diagnostic flowchart to the user's terminal.

    ``expected`` marks a known configuration state (e.g. no terminal image on
    this server): it is logged at WARNING so it is not mailed to the admins
    on every connection attempt. Real faults stay at ERROR.
    """
    rendered = pipeline.render()
    await consumer.send(text_data=rendered)
    log = logger.warning if expected else logger.error
    log(f"Pipeline failure: {pipeline.render_plain()}")


def _page_language(consumer) -> str:
    """The language chosen on the site (its cookie; English without one)."""
    from django.conf import settings

    cookies = getattr(consumer, "scope", {}).get("cookies") or {}
    return str(cookies.get(settings.LANGUAGE_COOKIE_NAME) or "")


async def _close_stopped(consumer) -> None:
    """The workspace is stopped: say so and close with 4409 (no reconnect;
    the page offers Start, the only way to start it again)."""
    await consumer.send(
        text_data=(
            "\r\n\x1b[1;33mYour SciTeX Workspace is stopped. "
            "Press Start to open a terminal.\x1b[0m\r\n"
        )
    )
    await consumer.close(code=CLOSE_CODE_STOPPED)


async def _wait_for_slurm_ready(consumer) -> bool:
    """Check SLURM readiness, waiting for daemon recovery if in transient state.

    Sends status messages to consumer's WebSocket.
    Returns True if node is ready, False if it failed.
    Closes the WebSocket with the appropriate code on failure.
    """
    from apps.workspace.console_app.services.terminal_broker.slurm_health import (
        ensure_node_ready,
        get_daemon,
    )

    node_ready, node_err = await asyncio.to_thread(ensure_node_ready)
    if node_ready:
        return True

    if node_err == "recovering":
        # Transient state — wait for daemon to fix it
        logger.info("SLURM node recovering — waiting for daemon (up to 60s)")
        await consumer.send(
            text_data="\x1b[1;33m⏳ Computing environment recovering, please wait...\x1b[0m\r\n"
        )
        daemon = await asyncio.to_thread(get_daemon)
        if daemon is not None:
            node_ready, node_err = await asyncio.to_thread(daemon.wait_for_ready, 60.0)
        if not node_ready:
            logger.error(f"SLURM recovery timed out: {node_err}")
            await consumer.send(
                text_data="\x1b[1;31m❌ Computing environment did not recover in time. Please try again shortly.\x1b[0m\r\n"
            )
            await consumer.close(code=4010)
            return False
        return True

    # Hard failure (node DOWN, SLURM not installed, etc.)
    logger.error(f"SLURM unavailable: {node_err}")
    await consumer.send(
        text_data="\x1b[1;31m❌ Computing resources temporarily unavailable. Please try again shortly.\x1b[0m\r\n"
    )
    await consumer.close(code=4010)
    return False


async def spawn_via_broker(consumer):
    """Spawn PTY via Terminal Broker (preferred method).

    Args:
        consumer: TerminalConsumer instance.
    """
    from .config import SLURM_CONTAINER_PATH, SLURM_USER_DATA_ROOT

    if await declined_when_off(consumer, require_console):
        return
    pipeline = PipelineStatus()
    pipeline.pass_stage("websocket")  # Already connected if we're here

    username = consumer.project.owner.username
    project_slug = consumer.project.slug
    user_data_dir = owner_folder(USER_DATA_ROOT, username)
    project_dir = user_data_dir / "proj" / project_slug
    slurm_user_dir = owner_folder(SLURM_USER_DATA_ROOT, username)
    slurm_project_dir = slurm_user_dir / "proj" / project_slug

    stage = "runtime configuration"
    try:
        validate_terminal_host_paths(SLURM_CONTAINER_PATH, str(SLURM_USER_DATA_ROOT))
        stage = "workspace setup"
        await ensure_workspace(user_data_dir, username, project_slug)

        stage = "AI config setup"
        await asyncio.to_thread(
            consumer._setup_ai_configs,
            user_data_dir,
            project_dir,
            consumer.project.name,
            username,
        )
    except TerminalConfigurationError as exc:
        logger.error("Terminal runtime configuration refused: %s", exc)
        pipeline.fail_stage("apptainer", str(exc))
        await _send_pipeline_failure(consumer, pipeline)
        await consumer.close(code=4003)
        return
    except Exception as exc:
        # Fail-loud, fail-closed: previously this propagated up and closed
        # the socket with a bare 1011 and zero frames.
        await send_decline(consumer, stage, exc, code=4010)
        return

    # Whether this server has a terminal image at all is decided by the shared
    # image alone; a start runs the project's own (terminal_start_path below).
    try:
        await asyncio.to_thread(require_base_container)
    except Exception as e:
        from .execution import ContainerNotFoundError

        if isinstance(e, ContainerNotFoundError):
            pipeline.fail_stage("apptainer", e.user_message)
            await _send_pipeline_failure(consumer, pipeline, expected=True)
            await consumer.close(code=4003)
            return
        await send_decline(consumer, "container selection", e, code=4010)
        return

    # Check SLURM availability; try daemon recovery for transient states
    slurm_available, slurm_status = await asyncio.to_thread(check_slurm_status)
    if not slurm_available:
        if not await _wait_for_slurm_ready(consumer):
            pipeline.pass_stage("broker")
            pipeline.fail_stage("slurm", slurm_status)
            await _send_pipeline_failure(consumer, pipeline)
            return

    pipeline.pass_stage("slurm")

    from apps.workspace.console_app.services.workspace_image import (
        terminal_start_path,
    )

    image_path, image_problem = await asyncio.to_thread(
        terminal_start_path, project_dir, username=username
    )

    try:
        from apps.workspace.console_app.services.terminal_client import (
            TerminalBrokerClient,
        )

        consumer.broker_client = TerminalBrokerClient()
        if not await consumer.broker_client.connect():
            pipeline.fail_stage("broker", "Failed to connect to broker")
            await _send_pipeline_failure(consumer, pipeline)
            raise Exception("Failed to connect to broker")

        pipeline.pass_stage("broker")

        # Set output callback to forward to WebSocket
        def on_output(data: bytes):
            asyncio.create_task(
                consumer.send(text_data=data.decode("utf-8", errors="replace"))
            )

        consumer.broker_client.set_output_callback(on_output)

        def on_session_state(msg: dict):
            import json

            if msg.get("state") == ENVIRONMENT_STOPPED:
                # Stopped (idle stop, Stop, Delete): close like a refused
                # spawn, so every terminal shows Start instead of reconnecting.
                asyncio.create_task(_close_stopped(consumer))
                return
            payload = json.dumps(msg)
            asyncio.create_task(consumer.send(text_data=f"\x1b]9997;{payload}\x07"))

        consumer.broker_client.set_session_state_callback(on_session_state)

        session_id = await consumer.broker_client.spawn(
            username=username,
            user_data_dir=slurm_user_dir,
            project_dir=slurm_project_dir,
            container_path=image_path,
            project_slug=project_slug,
            tmux_session=consumer.screen_session,
            provider=getattr(consumer, "provider", ""),
            start=getattr(consumer, "start_requested", False),
            language=_page_language(consumer),
        )

        if not session_id and (
            getattr(consumer.broker_client, "_last_spawn_code", "")
            == ENVIRONMENT_STOPPED
        ):
            # Not a failure: the workspace is stopped and only the user's
            # Start may start it. The page shows Start (close code 4409).
            await _close_stopped(consumer)
            return

        if not session_id:
            broker_error = (
                image_problem
                or getattr(consumer.broker_client, "_last_spawn_error", None)
                or "Failed to spawn terminal session"
            )
            pipeline.fail_stage("shell", broker_error)
            await _send_pipeline_failure(consumer, pipeline)
            raise Exception(broker_error)

        pipeline.pass_stage("apptainer")
        pipeline.pass_stage("shell")
        # The broker recorded the launch (the allocation's or the srun
        # shell's WorkloadSession row); nothing more to write here.
        logger.info(f"Terminal session started via broker: {session_id}")

    except Exception as e:
        logger.error(f"Broker spawn failed: {e}")
        if not pipeline.failed_stage:
            pipeline.fail_stage("shell", str(e))
            await _send_pipeline_failure(consumer, pipeline)
        # Use 4010 (transient/retry) for most spawn failures;
        # 4003 only for permanent issues (container not found, auth)
        await consumer.close(code=4010)


async def spawn_direct(consumer):
    """Spawn PTY directly via pty.fork() (fallback, deprecated).

    Args:
        consumer: TerminalConsumer instance.
    """
    from apps.workspace.console_app.services.terminal_provider import (
        DEFAULT_PROVIDER,
    )

    if getattr(consumer, "provider", DEFAULT_PROVIDER) != DEFAULT_PROVIDER:
        # Provider env injection is broker-only (the broker resolves the
        # user's key server-side). No silent fallback to the default
        # backend in deprecated direct mode.
        await consumer.send(
            text_data=(
                "\x1b[1;31m❌ Model-provider sessions need the terminal "
                "broker, which is currently unavailable. Retry shortly or "
                "open a default terminal.\x1b[0m\r\n"
            )
        )
        await consumer.close(code=4010)
        return

    username = consumer.project.owner.username

    def allowed():
        require_console()
        # A direct terminal runs under this process's account.
        require_own_account(username, own=False)

    if await declined_when_off(consumer, allowed):
        return
    project_slug = consumer.project.slug
    user_data_dir = owner_folder(USER_DATA_ROOT, username)
    project_dir = user_data_dir / "proj" / project_slug

    stage = "workspace setup"
    try:
        await ensure_workspace(user_data_dir, username, project_slug)

        stage = "AI config setup"
        # Auto-generate AI tool configs (user-home defaults + project-level)
        await asyncio.to_thread(
            consumer._setup_ai_configs,
            user_data_dir,
            project_dir,
            consumer.project.name,
            username,
        )
    except Exception as exc:
        await send_decline(consumer, stage, exc, code=4010)
        return

    try:
        container_path = await asyncio.to_thread(
            select_container, user_data_dir, project_dir
        )
    except Exception as e:
        from .execution import ContainerNotFoundError

        if isinstance(e, ContainerNotFoundError):
            await consumer.send(text_data=f"\x1b[1;33m{e.user_message}\x1b[0m\r\n")
            await consumer.close(code=4003)
            return
        await send_decline(consumer, "container selection", e, code=4010)
        return

    slurm_available, slurm_status = await asyncio.to_thread(check_slurm_status)
    if not slurm_available:
        # Permanent, fail-closed decline — previously closed 4003 with NO
        # message frame (a mute decline; the visitor saw nothing).
        await send_decline(
            consumer,
            "slurm",
            code=4003,
            detail=f"computing resources unavailable ({slurm_status})",
        )
        return

    # Record the srun job before forking it (the child execs immediately).
    from apps.workspace.console_app.services.workload_sessions import (
        begin_terminal_workload,
    )

    try:
        row, tags = await asyncio.to_thread(
            begin_terminal_workload,
            username,
            project_slug,
            {"scitex.terminal_mode": "direct"},
        )
    except Exception as exc:
        await send_decline(consumer, "workload recording", exc, code=4010)
        return
    consumer.workload_session_id = str(row.session_id)

    # Block signals during PTY fork to prevent "Interrupted system call"
    old_mask = signal.pthread_sigmask(
        signal.SIG_BLOCK,
        {signal.SIGCHLD, signal.SIGWINCH, signal.SIGINT, signal.SIGTERM},
    )

    try:
        consumer.pid, consumer.fd = pty.fork()
        # Register BEFORE anything else can fail: the SIGCHLD handler may
        # only reap pids it knows, and an unregistered pty child leaks a
        # zombie. No-op in the child (pid 0), which execs immediately.
        register_pty_child(consumer.pid)

        if consumer.pid == 0:
            signal.pthread_sigmask(signal.SIG_SETMASK, old_mask)
            try:
                exec_slurm_shell(
                    username,
                    user_data_dir,
                    project_dir,
                    container_path,
                    project_slug,
                    screen_session=consumer.screen_session,
                    tags=tags,
                )
            except Exception as e:
                import sys

                sys.stderr.write(
                    f"\x1b[1;31m❌ Failed to start terminal: {e}\x1b[0m\r\n"
                )
                sys.stderr.flush()
            os._exit(1)
    finally:
        if consumer.pid != 0:
            signal.pthread_sigmask(signal.SIG_SETMASK, old_mask)

    if consumer.pid != 0:
        consumer.reader_task = asyncio.create_task(_read_pty_direct(consumer))


async def _read_pty_direct(consumer):
    """Read from PTY and send to WebSocket (direct mode)."""
    try:
        while True:
            r, _, _ = await asyncio.to_thread(select.select, [consumer.fd], [], [], 0.1)
            if r:
                try:
                    data = await asyncio.to_thread(os.read, consumer.fd, 4096)
                    if data:
                        await consumer.send(
                            text_data=data.decode("utf-8", errors="replace")
                        )
                    else:
                        break
                except OSError:
                    break
    except Exception as e:
        logger.error(f"PTY read error: {e}")
    finally:
        await _record_direct_ended(consumer)
        await consumer.close()


async def _record_direct_ended(consumer):
    """The PTY closed, so its srun job ended: close the WorkloadSession row."""
    from apps.workspace.console_app.services.workload_sessions import (
        mark_stopped_by_session,
    )

    try:
        await asyncio.to_thread(
            mark_stopped_by_session, getattr(consumer, "workload_session_id", None)
        )
    except Exception:
        logger.exception("Could not record the end of a direct terminal job")


# EOF
