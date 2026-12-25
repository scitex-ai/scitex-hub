"""``python3 -I -m scitex_jupyter_helper {serve|sweep} [--config PATH] [--socket PATH]``."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from . import config as config_mod
from .server import serve
from .state import State
from .jobs import kill_all
from .sweep import sweep

DEFAULT_SOCKET = "/run/scitex-jupyter-helper/helper.sock"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scitex-jupyter-helper")
    parser.add_argument("command", choices=("serve", "sweep", "check-config", "kill-all"))
    parser.add_argument("--config", type=Path, default=config_mod.DEFAULT_PATH)
    parser.add_argument("--socket", default=DEFAULT_SOCKET)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        cfg = config_mod.load(args.config)
    except config_mod.ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    if args.command == "check-config":
        print("config ok")
        return 0
    if args.command == "kill-all":
        # Root-only kill switch on the host: works even if the hub is down.
        print(json.dumps(kill_all(cfg, State(cfg.state_dir))))
        return 0
    if args.command == "sweep":
        print(json.dumps(sweep(cfg, State(cfg.state_dir))))
        return 0
    serve(cfg, args.socket)
    return 0


if __name__ == "__main__":
    sys.exit(main())
