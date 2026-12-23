"""
TRIP File Backend — On-demand SSH file operations via paramiko SFTP.

Provides filesystem operations for TRIP projects without local data copies.
Each method opens a fresh SSH connection, performs the operation, and closes.
"""

import logging
import stat as stat_module

import paramiko

from ..models import TripProjectConfig

logger = logging.getLogger(__name__)


class TripFileBackend:
    """On-demand SSH file operations via paramiko SFTP."""

    def __init__(self, trip_config: TripProjectConfig):
        self.config = trip_config
        self.credential = trip_config.remote_credential
        self.remote_path = trip_config.remote_path

    def _connect(self) -> tuple[paramiko.SSHClient, paramiko.SFTPClient]:
        """Open SSH + SFTP connection."""
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            hostname=self.credential.ssh_host,
            port=self.credential.ssh_port,
            username=self.credential.ssh_username,
            key_filename=self.credential.private_key_path,
            timeout=15,
        )
        sftp = client.open_sftp()
        return client, sftp

    def _full_path(self, rel_path: str) -> str:
        """Join remote_path with relative path, with traversal guard.

        Uses component-wise containment (validate_remote_path_in_root), NOT a
        string prefix match: remote_path "/home/u/proj" must NOT admit a
        sibling "/home/u/proj-other/secret" that merely shares the prefix.

        NOTE: normpath cannot collapse symlinks on the far host, so this
        confines path SYNTAX only -- a remote symlink planted inside
        remote_path still escapes. Operator decision pending on paying for an
        SFTP-side realpath() per access.
        """
        import posixpath

        from .filesystem.permissions import (
            canonical_repository_relative_path,
            validate_remote_path_in_root,
        )

        if not rel_path:
            return posixpath.normpath(str(self.remote_path))
        relative = canonical_repository_relative_path(rel_path)
        if relative is None:
            raise ValueError("Repository path is not available")

        full = posixpath.normpath(
            posixpath.join(str(self.remote_path), relative.as_posix())
        )
        if not validate_remote_path_in_root(str(self.remote_path), full):
            raise ValueError(f"Path traversal detected: {rel_path}")
        return full

    def _safe_realpath(self, sftp, full: str) -> str | None:
        """Resolve remote symlinks and keep the result inside the project root."""
        from .filesystem.permissions import validate_remote_path_in_root

        root = sftp.normalize(str(self.remote_path))
        target = sftp.normalize(full)
        return target if validate_remote_path_in_root(root, target) else None

    def list_dir(self, rel_path: str = "") -> list[dict]:
        """List directory contents.

        Returns list of dicts with keys: name, type, path, mtime.
        """
        full = self._full_path(rel_path)
        client, sftp = self._connect()
        try:
            items = []
            for attr in sftp.listdir_attr(full):
                name = attr.filename
                if self._is_vcs_metadata(sftp, full, attr):
                    continue
                if name.startswith(".") and name not in [
                    ".git",
                    ".gitignore",
                    ".gitkeep",
                ]:
                    continue
                if name in ["__pycache__", "node_modules", ".venv", "venv"]:
                    continue

                is_dir = stat_module.S_ISDIR(attr.st_mode)
                import posixpath

                item_path = posixpath.join(rel_path, name) if rel_path else name
                items.append(
                    {
                        "name": name,
                        "type": "directory" if is_dir else "file",
                        "path": item_path,
                        "mtime": attr.st_mtime or 0,
                    }
                )
            items.sort(key=lambda x: (x["type"] != "directory", x["name"].lower()))
            return items
        finally:
            sftp.close()
            client.close()

    def read_file(self, rel_path: str) -> str:
        """Read file content as UTF-8 text."""
        full = self._full_path(rel_path)
        client, sftp = self._connect()
        try:
            safe = self._safe_realpath(sftp, full)
            if safe is None:
                raise FileNotFoundError(rel_path)
            with sftp.open(safe, "r") as f:
                return f.read().decode("utf-8")
        finally:
            sftp.close()
            client.close()

    def read_file_bytes(self, rel_path: str) -> bytes:
        """Read file as raw bytes (for binary files)."""
        full = self._full_path(rel_path)
        client, sftp = self._connect()
        try:
            safe = self._safe_realpath(sftp, full)
            if safe is None:
                raise FileNotFoundError(rel_path)
            with sftp.open(safe, "rb") as f:
                return f.read()
        finally:
            sftp.close()
            client.close()

    def write_file(self, rel_path: str, content: str) -> None:
        """Write text content to file (creates parent dirs if needed)."""
        full = self._full_path(rel_path)
        client, sftp = self._connect()
        try:
            self._ensure_parent_dirs(sftp, full)
            with sftp.open(full, "w") as f:
                f.write(content.encode("utf-8"))
        finally:
            sftp.close()
            client.close()

    def delete(self, rel_path: str) -> None:
        """Delete file or directory."""
        full = self._full_path(rel_path)
        client, sftp = self._connect()
        try:
            try:
                attr = sftp.stat(full)
            except FileNotFoundError:
                raise FileNotFoundError(f"Not found: {rel_path}") from None

            if stat_module.S_ISDIR(attr.st_mode):
                self._rmtree(sftp, full)
            else:
                sftp.remove(full)
        finally:
            sftp.close()
            client.close()

    def exists(self, rel_path: str) -> bool:
        """Check if path exists on remote."""
        full = self._full_path(rel_path)
        client, sftp = self._connect()
        try:
            safe = self._safe_realpath(sftp, full)
            if safe is None:
                return False
            sftp.stat(safe)
            return True
        except FileNotFoundError:
            return False
        finally:
            sftp.close()
            client.close()

    def is_file(self, rel_path: str) -> bool:
        """Check if path is a file on remote."""
        full = self._full_path(rel_path)
        client, sftp = self._connect()
        try:
            safe = self._safe_realpath(sftp, full)
            if safe is None:
                return False
            attr = sftp.stat(safe)
            return stat_module.S_ISREG(attr.st_mode)
        except FileNotFoundError:
            return False
        finally:
            sftp.close()
            client.close()

    def build_tree(
        self, rel_path: str = "", max_depth: int = 10, depth: int = 0
    ) -> list[dict]:
        """Build recursive file tree (for sidebar)."""
        full = self._full_path(rel_path)
        client, sftp = self._connect()
        try:
            return self._build_tree_recursive(sftp, full, rel_path, max_depth, depth)
        finally:
            sftp.close()
            client.close()

    @staticmethod
    def _is_vcs_metadata(sftp, folder: str, attr) -> bool:
        """``filesystem.permissions.is_vcs_metadata`` for an entry over SFTP."""
        import posixpath

        from .filesystem.permissions import VCS_METADATA_COMPONENTS

        name = attr.filename
        if name.casefold() in VCS_METADATA_COMPONENTS:
            return True
        if name != "CVS" or not stat_module.S_ISDIR(attr.st_mode):
            return False
        return {"Entries", "Root"} <= set(sftp.listdir(posixpath.join(folder, name)))

    def _build_tree_recursive(
        self, sftp, full_path, rel_path, max_depth, depth
    ) -> list[dict]:
        """Recursive tree builder using existing SFTP connection."""
        items = []
        try:
            for attr in sftp.listdir_attr(full_path):
                name = attr.filename
                if self._is_vcs_metadata(sftp, full_path, attr):
                    continue
                if name.startswith(".") and name not in [
                    ".git",
                    ".gitignore",
                    ".gitkeep",
                ]:
                    continue
                if name in ["__pycache__", "node_modules", ".venv", "venv"]:
                    continue

                is_dir = stat_module.S_ISDIR(attr.st_mode)
                import posixpath

                item_path = posixpath.join(rel_path, name) if rel_path else name
                child_full = posixpath.join(full_path, name)

                item_data = {
                    "name": name,
                    "type": "directory" if is_dir else "file",
                    "path": item_path,
                    "mtime": attr.st_mtime or 0,
                }

                if is_dir and depth < max_depth:
                    item_data["children"] = self._build_tree_recursive(
                        sftp, child_full, item_path, max_depth, depth + 1
                    )

                items.append(item_data)
        except PermissionError:
            pass
        except IOError:
            pass

        items.sort(key=lambda x: (x["type"] != "directory", x["name"].lower()))
        return items

    def _ensure_parent_dirs(self, sftp, full_path: str) -> None:
        """Create parent directories recursively."""
        import posixpath

        parent = posixpath.dirname(full_path)
        if parent == self.remote_path or parent == "/":
            return
        try:
            sftp.stat(parent)
        except FileNotFoundError:
            self._ensure_parent_dirs(sftp, parent)
            sftp.mkdir(parent)

    def _rmtree(self, sftp, path: str) -> None:
        """Recursively remove directory."""
        for attr in sftp.listdir_attr(path):
            import posixpath

            child = posixpath.join(path, attr.filename)
            if stat_module.S_ISDIR(attr.st_mode):
                self._rmtree(sftp, child)
            else:
                sftp.remove(child)
        sftp.rmdir(path)


def get_trip_backend(project) -> TripFileBackend:
    """Get TripFileBackend for a remote project with TRIP connection mode.

    Args:
        project: Project instance with project_type="remote" and
                 remote_config.connection_mode="trip"

    Returns:
        TripFileBackend instance

    Raises:
        ValueError: If project is not a remote/TRIP project
    """
    if project.project_type == "remote":
        config = project.remote_config
        return TripFileBackend(config)
    raise ValueError(f"Not a remote project: {project.project_type}")


# EOF
