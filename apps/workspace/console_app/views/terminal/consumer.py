"""
Real PTY Terminal — WebSocket consumer with full PTY support.

Broker (preferred): Django WS → Terminal Broker → srun → Apptainer → bash
Direct (fallback):  Django WS → pty.fork() → srun → Apptainer → bash
TRIP/Remote:        Django WS → pty.fork() → ssh → remote bash
"""

import asyncio
import logging
import os
import signal
import termios

from channels.generic.websocket import AsyncWebsocketConsumer

from apps.infra.project_app.models import Project
from apps.workspace.console_app.views.terminal.pty_children import (
    reap_registered_children,
)

from .consumer_events import ChannelEventsMixin

logger = logging.getLogger(__name__)


async def _check_broker():
    """Check if terminal broker is available (re-checks each time)."""
    try:
        from apps.workspace.console_app.services.terminal_client import (
            is_broker_available,
        )

        return await is_broker_available()
    except Exception:
        return False


#: What a refused user reads in the terminal.
ACCESS_MESSAGES = {
    "none": "Access denied - no permission for this project",
    "collaborator": (
        "The terminal of a shared project opens for its owner only. "
        "Open a terminal in one of your own projects."
    ),
}


def terminal_access(user, project) -> str:
    """``owner``, ``collaborator`` or ``none``. Only ``owner`` gets a shell.

    A project terminal runs in the OWNER's compute allocation: the owner's
    compute uid with the owner's whole user directory mounted, billed to the
    owner. A collaborator's shell there would act as the owner, so it is
    refused until a collaborator's terminal runs as their own uid with only
    the shared project mounted (card sec1216-collaborator-terminal-runs-as-owner).
    """
    if not getattr(user, "is_authenticated", False):
        return "none"
    if user.pk == project.owner_id:
        return "owner"
    if project.collaborators.filter(pk=user.pk).exists():
        return "collaborator"
    return "none"


# Fallback: SIGCHLD handler for direct pty.fork() mode
def _sigchld_handler(signum, frame):
    """Reap the pty children THIS module forked, and nothing else.

    This used to be `os.waitpid(-1, os.WNOHANG)` in a loop — reap ANY child of
    this process. Since the handler is installed at IMPORT (below), and
    importing the URLconf installs it, that made every `subprocess.run` in the
    Django process liable to report returncode 0 for a command that failed:
    the handler collected the child first, so Popen.wait() got ECHILD.

    Measured 2026-09-06 — `bash -c "echo hi; exit 1"` returned 0 after the
    URLconf was imported, and 1 without it. See pty_children.py for the full
    write-up and the call-site gate.
    """
    reap_registered_children()


# Only install if not already handled (for fallback mode)
try:
    if signal.getsignal(signal.SIGCHLD) == signal.SIG_DFL:
        signal.signal(signal.SIGCHLD, _sigchld_handler)
except (ValueError, OSError):
    pass


class TerminalConsumer(ChannelEventsMixin, AsyncWebsocketConsumer):
    """
    WebSocket consumer for PTY terminal.

    Spawns interactive shell via Terminal Broker (preferred) or direct
    pty.fork() (fallback). Uses SLURM + Apptainer for:
    - Security: Container isolation, no root access
    - Fairness: SLURM scheduling, per-user limits
    - Consistency: Same architecture dev/prod/HPC

    Channel event handlers (tts_speak, media_display, capture_request)
    are provided by ChannelEventsMixin.
    """

    async def connect(self):
        """Accept WebSocket connection and spawn PTY"""
        self.user = self.scope["user"]
        # Broker mode attributes
        self.broker_client = None
        # Direct mode attributes (fallback)
        self.pid = None
        self.fd = None
        self.reader_task = None
        self.use_broker = False

        # Get project ID from query params
        query_params = dict(
            (
                x.split("=")
                for x in self.scope["query_string"].decode().split("&")
                if "=" in x
            )
        )
        project_id = query_params.get("project_id")
        self.screen_session = query_params.get(
            "session", query_params.get("tmux_session", "scitex-0")
        )
        # Model-provider id for this session (Option A model-agnostic
        # agent sessions). An identifier only — validated against the
        # server-side registry below and again inside the broker; the
        # API key is never taken from the client.
        requested_provider = query_params.get("provider", "")
        # The user pressed Start on a stopped terminal. Without it the
        # terminal only attaches to a running environment: a page load or
        # a reconnect never starts (and bills) one.
        self.start_requested = query_params.get("start") == "1"

        if not project_id:
            await self.accept()
            await self.send(text_data="\x1b[1;31m❌ No project specified\x1b[0m\r\n")
            await self.close(code=4002)
            return

        try:
            # project_id=0 means "home project" (used by AI panel console mode)
            if project_id == "0":
                if not self.user.is_authenticated:
                    await self.accept()
                    await self.send(
                        text_data="\x1b[1;31m❌ Authentication required for home terminal\x1b[0m\r\n"
                    )
                    await self.close(code=4001)
                    return
                self.project = await asyncio.to_thread(
                    lambda: (
                        Project.objects.select_related("owner")
                        .filter(owner=self.user, is_home=True)
                        .first()
                    )
                )
                if not self.project:
                    # Fall back to default-project, then oldest owned project
                    self.project = await asyncio.to_thread(
                        lambda: (
                            Project.objects.select_related("owner")
                            .filter(owner=self.user, slug="default-project")
                            .first()
                            or Project.objects.select_related("owner")
                            .filter(owner=self.user)
                            .order_by("id")
                            .first()
                        )
                    )
                if not self.project:
                    await self.accept()
                    await self.send(
                        text_data="\x1b[1;31m❌ No projects found. Create a project first.\x1b[0m\r\n"
                    )
                    await self.close(code=4002)
                    return
            else:
                self.project = await asyncio.to_thread(
                    Project.objects.select_related("owner").get, id=project_id
                )

            # Session values never confer identity: private compute requires an
            # authenticated owner (see may_open_terminal for collaborators).
            access = await asyncio.to_thread(terminal_access, self.user, self.project)

            if access != "owner":
                await self.accept()
                await self.send(
                    text_data=f"\x1b[1;31m❌ {ACCESS_MESSAGES[access]}\x1b[0m\r\n"
                )
                await self.close(code=4001)
                return

        except Project.DoesNotExist:
            await self.accept()
            await self.send(text_data="\x1b[1;31m❌ Project not found\x1b[0m\r\n")
            await self.close(code=4002)
            return

        # Validate the model-provider request (role + ownership gate).
        # Fail-loud: unknown ids, readonly visitors, anonymous sessions
        # and non-owners get an explanation instead of a silent default.
        from apps.workspace.console_app.services.terminal_provider import (
            TerminalProviderError,
            validate_provider_request,
        )

        try:
            self.provider = validate_provider_request(
                requested_provider, self.user, self.project.owner
            )
        except TerminalProviderError as e:
            await self.accept()
            await self.send(text_data=f"\x1b[1;31m❌ {e}\x1b[0m\r\n")
            await self.close(code=4008)
            return

        # Spend controls: an interactive session on the hub's compute is
        # billable to the project OWNER (the broker allocates per owner).
        # Refused at the monthly cap or on a restricted account, with the reason
        # and the link to raise the cap written into the terminal. Remote/TRIP
        # projects run on the user's own machine and are not billed.
        from apps.infra.spend_app.services import gate
        from apps.infra.spend_app.services.enforcement import require_terminal

        try:
            if self.project.project_type != "remote":
                await asyncio.to_thread(require_terminal, self.project.owner)
        except gate.Refused as e:
            await self.accept()
            await self.send(text_data=f"\x1b[1;31m❌ {e.message}\x1b[0m\r\n")
            await self.close(code=4403 if e.code.startswith("account_") else 4402)
            return

        await self.accept()
        await self._run_post_accept_setup()

    async def _run_post_accept_setup(self):
        """Run the post-accept setup pipeline, declining LOUDLY on failure.

        An unhandled exception between accept() and the first send used to
        close the socket with a bare 1011 and ZERO frames — the visitor saw
        nothing. Instead: log the full traceback (prod daphne logs name the
        real exception), send a visible ❌ frame naming the failed stage,
        and close with a specific 4xxx code. Fail-closed: no fallback
        execution path is ever taken here.
        """
        from .decline import send_decline

        try:
            await self._post_accept_setup()
        except Exception as exc:
            stage = getattr(self, "_setup_stage", "setup")
            await send_decline(self, stage, exc, code=4010)

    async def _post_accept_setup(self):
        """Post-accept setup: channel groups, then session dispatch."""
        self._setup_stage = "channel groups"

        # Join speech channel group so TTS relay can push to this browser
        if self.user.is_authenticated:
            self.speech_group = f"speech_{self.user.username}"
            await self.channel_layer.group_add(self.speech_group, self.channel_name)
        else:
            self.speech_group = None

        # Join capture channel group for on-site page capture
        if self.user.is_authenticated:
            self.capture_group = f"capture_{self.user.username}"
            await self.channel_layer.group_add(self.capture_group, self.channel_name)
        else:
            self.capture_group = None

        self._setup_stage = "session dispatch"

        # Remote: dispatch based on connection_mode
        if self.project.project_type == "remote":
            from apps.workspace.console_app.services.terminal_provider import (
                DEFAULT_PROVIDER,
            )

            if self.provider != DEFAULT_PROVIDER:
                # Remote/TRIP shells run on the user's own machine over
                # SSH — the hub cannot (and must not) inject API keys
                # there. Fail loud instead of silently ignoring the pick.
                await self.send(
                    text_data=(
                        "\x1b[1;31m❌ Model providers are not available for "
                        "remote-connection projects — the terminal runs on "
                        "your own machine.\x1b[0m\r\n"
                    )
                )
                await self.close(code=4008)
                return
            if (
                hasattr(self.project, "remote_config")
                and self.project.remote_config.connection_mode == "trip"
            ):
                from .trip_spawn import spawn_trip_ssh

                await spawn_trip_ssh(self)
            else:
                from .remote_spawn import spawn_remote_ssh

                await spawn_remote_ssh(self)
            return

        self._setup_stage = "terminal spawn"

        # Try broker first, fall back to direct mode
        if await _check_broker():
            logger.info("Using terminal broker for PTY")
            self.use_broker = True
            from .broker_spawn import spawn_via_broker

            await spawn_via_broker(self)
        else:
            logger.warning(
                "Terminal broker unavailable, using direct pty.fork() (deprecated)"
            )
            self.use_broker = False
            from .broker_spawn import spawn_direct

            await spawn_direct(self)

    async def receive(self, text_data):
        """Receive data from WebSocket and write to PTY."""
        try:
            if text_data.startswith("resize:"):
                _, rows, cols = text_data.split(":")
                await self._resize(int(rows), int(cols))
            elif text_data == "restart:":
                if self.use_broker and self.broker_client:
                    await self.broker_client.restart()
            elif text_data == "stop_allocation:":
                if self.use_broker and self.broker_client:
                    username = self.project.owner.username
                    project_slug = self.project.slug
                    await self.broker_client.stop_allocation(username, project_slug)
            else:
                await self._write_input(text_data.encode("utf-8"))
        except Exception as e:
            logger.error(f"PTY write error: {e}")

    async def _write_input(self, data: bytes):
        """Write input to terminal."""
        if self.use_broker and self.broker_client:
            await self.broker_client.send_input(data)
        elif self.fd is not None:
            await asyncio.to_thread(os.write, self.fd, data)

    async def _resize(self, rows: int, cols: int):
        """Resize terminal."""
        if self.use_broker and self.broker_client:
            await self.broker_client.resize(rows, cols)
        elif self.fd is not None:
            try:
                await asyncio.to_thread(termios.tcsetwinsize, self.fd, (rows, cols))
            except Exception as e:
                logger.error(f"PTY resize error: {e}")

    @staticmethod
    def _setup_ai_configs(user_data_dir, project_dir, project_name, username=""):
        """Generate AI tool configs: user-home defaults + project-level overrides."""
        from apps.workspace.console_app.services.agents_config import (
            ensure_agents_config,
            ensure_claude_config,
        )

        kw = {"force": True, "username": username}
        # User-home defaults (power users can customize via dotfiles)
        ensure_agents_config(user_data_dir, project_name="home", **kw)
        ensure_claude_config(user_data_dir, user_data_dir, project_name="home", **kw)
        # Project-level configs (override user defaults)
        ensure_agents_config(project_dir, project_name=project_name, **kw)
        ensure_claude_config(
            user_data_dir, project_dir, project_name=project_name, **kw
        )

    async def disconnect(self, close_code):
        """Clean up on disconnect.

        Broker mode: Only disconnect the client socket. The PTY session
        continues running so the user can reattach later.

        Direct mode (fallback): Kill the PTY process (no persistence).
        """
        # Leave channel groups
        if getattr(self, "speech_group", None):
            await self.channel_layer.group_discard(self.speech_group, self.channel_name)
        if getattr(self, "capture_group", None):
            await self.channel_layer.group_discard(
                self.capture_group, self.channel_name
            )

        if self.use_broker and self.broker_client:
            # Broker mode: detach only — session persists for reattach
            await self.broker_client.disconnect_only()
            self.broker_client = None
        else:
            # Direct mode cleanup
            if self.reader_task:
                self.reader_task.cancel()

            if self.pid and self.pid > 0:
                try:
                    os.kill(self.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass

                try:
                    await asyncio.to_thread(os.waitpid, self.pid, os.WNOHANG)
                except ChildProcessError:
                    pass
                except Exception as e:
                    logger.debug(f"waitpid error (non-critical): {e}")

            if self.fd:
                try:
                    os.close(self.fd)
                except OSError:
                    pass


# EOF
