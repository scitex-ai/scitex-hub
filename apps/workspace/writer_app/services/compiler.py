"""
Compilation service using scitex.writer.Writer API.

Provides live compilation and PDF generation for manuscripts.
"""

import logging
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Callable, Dict, Optional

# Lazy imports to avoid pydantic/fastmcp version conflict at startup
if TYPE_CHECKING:
    from scitex.writer import Writer
    from scitex_writer._compile import CompilationResult

logger = logging.getLogger(__name__)

# Runtime lazy import helpers
_Writer = None
_CompilationResult = None


def _get_writer_class():
    global _Writer
    if _Writer is None:
        from scitex.writer import Writer

        _Writer = Writer
    return _Writer


def _get_compilation_result_class():
    global _CompilationResult
    if _CompilationResult is None:
        from scitex_writer._compile import CompilationResult

        _CompilationResult = CompilationResult
    return _CompilationResult


def get_paper_claims() -> SimpleNamespace:
    """The Writer's functions for the claims of a paper: load, add_many, render.

    To be replaced by the public port ``scitex_writer.claims`` with the names
    ``load_claims``, ``add_claims`` and ``render_claims`` once the Writer has it.
    """
    from scitex_writer import claim
    from scitex_writer._mcp.handlers._claim_store import load_store_claims

    return SimpleNamespace(
        load=load_store_claims, add_many=claim.add_many, render=claim.render
    )


def finished_api_compiles(job_id: str = "") -> list:
    """The finished PDF compiles of the Writer's API that are still kept.

    With ``job_id`` that job only (empty: not finished, not kept, or not one of
    these). Each is the job's record: ``id``, ``owner`` (a hash of who asked),
    ``created_at`` and ``error`` (``None``, or a problem with ``code`` and
    ``status``). Empty where this process has no compile service.

    To be replaced by a public port of scitex-writer:
    ``from scitex_writer.compile import finished_jobs`` with
    ``finished_jobs(job_id="") -> list[dict]``. Until a release has it, this
    reads the job folder through the package's own modules.
    """
    import json

    from scitex_sdk.app.api_exec import ApiProblem
    from scitex_writer._rest import _handlers, _pool

    if job_id and not _pool.JOB_ID_RE.match(job_id):
        return []
    try:
        folder = Path(_handlers.spool())
    except ApiProblem:  # no compile service here
        return []
    found = []
    for path in folder.glob(f"*/done/{job_id or '*'}/job.json"):
        try:
            found.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):  # removed meanwhile
            logger.warning("compile job %s could not be read", path.parent.name)
    return found


def compile_port():
    """``scitex_writer.compile``, for papers that are made in separate containers.

    An older scitex-writer does not know the setting that names the containers
    and would start the engine in this process: it is refused. 2.60.0 is the
    first that knows it; ``compiling_for`` came with it.
    """
    from scitex_writer import compile as port

    if not hasattr(port, "compiling_for"):
        raise RuntimeError("compiling in containers needs scitex-writer 2.60.0")
    return port


class CompilerService:
    """Service for managing LaTeX manuscript compilation."""

    def __init__(self, project_dir: Path):
        """Initialize compilation service for a project directory."""
        self.project_dir = Path(project_dir)
        self.writer: Optional[Writer] = None
        self.is_compiling = False
        self.last_compilation: Optional[CompilationResult] = None

    def get_writer(self) -> "Writer":
        """Get or create Writer instance."""
        if self.writer is None:
            Writer = _get_writer_class()
            self.writer = Writer(self.project_dir, git_strategy="parent")
        return self.writer

    def compile_manuscript(
        self,
        content: Optional[str] = None,
        timeout: int = 300,
        on_progress: Optional[Callable[[int, str], None]] = None,
    ) -> Dict[str, Any]:
        """
        Compile manuscript to PDF.

        Args:
            content: LaTeX content to compile (if None, uses file content)
            timeout: Compilation timeout in seconds
            on_progress: Callback for progress updates (progress_percent, status_message)

        Returns:
            Dictionary with compilation result
        """
        if self.is_compiling:
            return {
                "success": False,
                "error": "Compilation already in progress",
                "job_id": None,
            }

        try:
            self.is_compiling = True
            writer = self.get_writer()

            # Update content if provided
            if content:
                # Write content to manuscript file
                # TODO: Write to appropriate section files
                pass

            if on_progress:
                on_progress(25, "Preparing files...")

            # Compile manuscript
            result = writer.compile_manuscript(timeout=timeout)
            self.last_compilation = result

            if on_progress:
                on_progress(
                    100,
                    "Compilation complete" if result.success else "Compilation failed",
                )

            return {
                "success": result.success,
                "pdf_url": str(result.output_pdf) if result.output_pdf else None,
                "error": result.error if not result.success else None,
                "log": result.log,
                "job_id": None,  # Not needed with synchronous compilation
            }

        except Exception as e:
            logger.error(f"Compilation error: {e}")
            return {"success": False, "error": str(e), "job_id": None}
        finally:
            self.is_compiling = False

    def watch_manuscript(
        self, on_compile: Optional[Callable[[Dict[str, Any]], None]] = None
    ) -> None:
        """
        Start watching manuscript for changes and auto-compile.

        Args:
            on_compile: Callback when compilation completes
        """
        writer = self.get_writer()

        def compile_callback(result: CompilationResult):
            """Handle compilation result."""
            if on_compile:
                on_compile(
                    {
                        "success": result.success,
                        "pdf_url": (
                            str(result.output_pdf) if result.output_pdf else None
                        ),
                        "error": result.error if not result.success else None,
                        "log": result.log,
                    }
                )

        # Start watching in background thread
        def watch_thread():
            try:
                writer.watch(on_compile=compile_callback)
            except Exception as e:
                logger.error(f"Watch error: {e}")

        thread = threading.Thread(target=watch_thread, daemon=True)
        thread.start()

    def get_pdf(self, doc_type: str = "manuscript") -> Optional[Path]:
        """Get compiled PDF path."""
        writer = self.get_writer()
        return writer.get_pdf(doc_type=doc_type)

    def is_compiling_status(self) -> bool:
        """Check if compilation is in progress."""
        return self.is_compiling


# Global compilation services registry
_compiler_instances: Dict[str, CompilerService] = {}


def get_compiler(project_dir: Path) -> CompilerService:
    """Get or create compiler instance for project."""
    key = str(project_dir.absolute())
    if key not in _compiler_instances:
        _compiler_instances[key] = CompilerService(project_dir)
    return _compiler_instances[key]
