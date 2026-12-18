"""Run the REAL scitex-jupyter-helper (deployment/host-setup/jupyter-helper) on a temp socket.

No imitation: the helper process is the shipped package, started with its own
CLI and a config pointing at a scratch host. That scratch host is
tests/deployment/host_setup/jupyter_helper/conftest.py:Host, whose
useradd/groupadd/passwd/sbatch scripts really edit a scratch etc dir.

Without root, the real helper creates accounts and labels the project dir
(the project gid is the test's own group). Its submit stops at chowning the
session dir to the job uid, which only root may do. The full start path is
therefore exercised end to end with the installed root helper on the dev host.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[5]
HELPER_DIR = REPO / "deployment/host-setup/jupyter-helper"
sys.path.insert(0, str(REPO))
from tests.deployment.host_setup.jupyter_helper.conftest import Host  # noqa: E402

MY_GID = os.getgid()


def _toml(data: dict) -> str:
    lines, tables = [], {}
    for key, value in data.items():
        if isinstance(value, dict):
            tables[key] = value
        else:
            lines.append(
                f"{key} = {value!r}" if isinstance(value, int) else f'{key} = "{value}"'
            )
    for name, table in tables.items():
        lines.append(f"[{name}]")
        for key, value in table.items():
            lines.append(
                f"{key} = {value!r}" if isinstance(value, int) else f'{key} = "{value}"'
            )
    return "\n".join(lines) + "\n"


class RealHelper:
    def __init__(self):
        # Unix socket paths are limited to ~108 bytes; keep the root short.
        self.root = Path(tempfile.mkdtemp(prefix="rh", dir="/tmp"))
        self.host = Host(self.root / "h")
        self.socket_path = str(self.root / "helper.sock")
        data = self.host.config_dict(
            gid_min=MY_GID, gid_max=MY_GID, uid_min=20000, uid_max=59999
        )
        self.config_path = self.root / "config.toml"
        self.config_path.write_text(_toml(data))
        code = (
            "import sys; sys.path.insert(0, %r); "
            "from scitex_jupyter_helper.__main__ import main; "
            "sys.exit(main(sys.argv[1:]))" % str(HELPER_DIR)
        )
        self.proc = subprocess.Popen(
            [sys.executable, "-I", "-c", code, "serve",
             "--config", str(self.config_path), "--socket", self.socket_path],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )  # fmt: skip
        for _ in range(100):
            if os.path.exists(self.socket_path):
                return
            if self.proc.poll() is not None:
                raise RuntimeError(self.proc.stdout.read().decode())
            time.sleep(0.05)
        raise RuntimeError("helper did not start")

    def audit_verbs(self) -> list[str]:
        import json

        path = self.host.state_dir / "audit.log"
        if not path.exists():
            return []
        return [json.loads(ln).get("verb", "?") for ln in path.read_text().splitlines()]

    def stop(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        shutil.rmtree(self.root, ignore_errors=True)
