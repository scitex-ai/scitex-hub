#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# File: ./scripts/maintenance/_umami_digest/runner.py
"""Run the SQL read-only, explain failures without secrets, write the dated report."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

WAITING_FOR_ROLE = (
    "waiting for read-only role (umami_digest and its SSH key on the database host)"
)
_ROLE_PENDING = re.compile(
    r'role "umami_digest" does not exist'
    r"|password authentication failed"
    r"|no pg_hba\.conf entry"
    r"|Permission denied \(publickey"
    r"|Identity file .* not accessible"
    r"|Can't open user config file",
    re.IGNORECASE,
)
_SECRETISH = re.compile(
    r"(password|passwd|pwd|secret|token)\s*[=:]\s*\S+", re.IGNORECASE
)


class DigestError(RuntimeError):
    """The digest could not be produced; the message is safe to log."""


def run_psql(sql: str, args: argparse.Namespace) -> dict:
    env = dict(os.environ)
    env["PGOPTIONS"] = (
        env.get("PGOPTIONS", "") + " -c default_transaction_read_only=on"
    ).strip()
    psql = ["psql", "-X", "-q", "-At", "-v", "ON_ERROR_STOP=1"]
    if args.ssh_host:
        # The key's forced command on the database host runs psql as umami_digest,
        # read-only, with this SQL as its single query; nothing here picks the role.
        cmd = ["ssh", "-T", "-o", "BatchMode=yes"]
        if args.ssh_config:
            cmd += ["-F", str(Path(args.ssh_config).expanduser())]
        cmd.append(args.ssh_host)
    elif args.docker_container:
        cmd = [
            "docker",
            "exec",
            "-i",
            "-e",
            f"PGOPTIONS={env['PGOPTIONS']}",
            args.docker_container,
            *psql,
            "-U",
            args.db_user,
            "-d",
            args.db_name,
        ]
    else:
        if re.search(r"password\s*=|:[^@/]*@", args.dsn):
            raise DigestError(
                "refusing a DSN with a password; use ~/.pgpass or PGPASSFILE"
            )
        cmd = [*psql, "-d", args.dsn]
    try:
        out = subprocess.run(
            cmd,
            input=sql,
            capture_output=True,
            text=True,
            env=env,
            timeout=args.timeout,
        )
    except subprocess.TimeoutExpired:
        raise DigestError(f"query timed out after {args.timeout} s") from None
    except OSError as exc:
        raise DigestError(f"cannot run {cmd[0]}: {exc.strerror}") from None
    if out.returncode != 0:
        raise DigestError(
            f"query failed ({out.returncode}): {out.stderr.strip()[:500]}"
        )
    try:
        return json.loads(out.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        raise DigestError("query returned no JSON row") from None


def failure_note(err: Exception) -> str:
    """One short, secret-free line saying why there is no digest."""
    text = str(err)
    if _ROLE_PENDING.search(text):
        return WAITING_FOR_ROLE
    first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "unknown")
    return "digest failed: " + _SECRETISH.sub(r"\1=<redacted>", first)[:200]


def write_report(out_dir: "Path | str", text: str, day: dt.date) -> Path:
    """Write ``<out_dir>/<YYYY-MM-DD>.md`` atomically (temp file, then rename)."""
    out_dir = Path(out_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{day:%Y-%m-%d}.md"
    body = f"# Umami digest {day:%Y-%m-%d}\n\n```text\n{text.rstrip()}\n```\n"
    fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", dir=out_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(body)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return target
