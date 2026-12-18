#!/usr/bin/env python3
# stx-allow-file: STX-S001, STX-S003  (reason: stdlib dev-host deployment tool run with the host python; it drives docker and produces no research data)
"""Dev django overlays: one directory, one file per role, one way to recreate.

Why: dev django is recreated by several agents, each adding its own compose
overlay (a Live Paper release, a Writer install, ...). Each rebuilt the
``-f`` list by hand from the running container's label, and one rebuild
silently lost the last file (a newline-less list read with ``while read``),
dropping another agent's Writer bind (2026-12-12). This command makes the list
a function of files on disk:

    <overlays>/base-config-files.txt   the base compose files, one per line
    <overlays>/<role>.compose.json     one overlay per role, e.g. live-paper

Each role file names itself in a compose extension field, which compose ignores:

    {"x-scitex-overlay": {"role": "live-paper", "distribution": "scitex-live-paper",
                          "version": "0.5.39"},
     "services": {"django": {...}}}

``apply --role R --file F`` installs F as the role's file (the previous one is
kept), takes the compose lock, writes a ROLLBACK entry, recreates django with
the base files plus every role file, then fails loudly unless the container's
own list is exactly the one built, every other role's distribution kept its
version and role R's has the version F declares.

Usage (on the dev host, from a scitex-hub checkout):
    python3 deployment/dev/dev_django_overlays.py show
    python3 deployment/dev/dev_django_overlays.py apply --role live-paper --file new.compose.json [--dry-run]
"""

from __future__ import annotations

import argparse
import fcntl
import json
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

DEFAULTS = {
    "overlays": "/scratch/ywatanabe/dev-django-overlays",
    "container": "scitex-hub-dev-django-1",
    "service": "django",
    "lock": "/scratch/ywatanabe/scitex-hub-dev-compose.lock",
    "rollback_log": "/scratch/ywatanabe/redeploy-dev-1203/ROLLBACK-1204.md",
}
BASE_LIST = "base-config-files.txt"
SUFFIX = ".compose.json"
LABEL_FILES = "com.docker.compose.project.config_files"
LABEL_DIR = "com.docker.compose.project.working_dir"
LABEL_PROJECT = "com.docker.compose.project"


class OverlayError(RuntimeError):
    """A refused or failed overlay operation; the message says what to fix."""


# ---------------------------------------------------------------- pure logic


def split_lines(text: str) -> list[str]:
    """Non-empty lines, the last one kept whether or not it ends in a newline."""
    return [line.strip() for line in text.splitlines() if line.strip()]


def split_label(label: str) -> list[str]:
    """The compose config-files label (comma-separated) as a list."""
    return [part.strip() for part in label.split(",") if part.strip()]


def role_meta(path: Path) -> dict:
    """The ``x-scitex-overlay`` block of a role file, checked against its name."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise OverlayError(f"{path}: not readable JSON ({exc})") from None
    meta = data.get("x-scitex-overlay")
    if not isinstance(meta, dict) or not meta.get("role"):
        raise OverlayError(f"{path}: no x-scitex-overlay.role block")
    if path.name != meta["role"] + SUFFIX:
        raise OverlayError(f"{path}: file name must be {meta['role']}{SUFFIX}")
    if not isinstance(data.get("services"), dict):
        raise OverlayError(f"{path}: no services")
    return meta


def role_files(overlays: Path) -> list[Path]:
    """Every role file, in name order (the order compose merges them in)."""
    return sorted(p for p in overlays.glob("*" + SUFFIX) if p.is_file())


def compose_files(overlays: Path) -> list[str]:
    """The full ordered ``-f`` list: the base files, then every role file."""
    base_path = overlays / BASE_LIST
    if not base_path.is_file():
        raise OverlayError(f"{base_path} missing: the overlays directory is not set up")
    base = split_lines(base_path.read_text(encoding="utf-8"))
    roles = [str(p) for p in role_files(overlays)]
    for meta_path in role_files(overlays):
        role_meta(meta_path)
    clash = sorted(set(base) & set(roles))
    if clash:
        raise OverlayError(f"role files also listed as base files: {clash}")
    return base + roles


def check_complete(files: list[str], args: list[str]) -> None:
    """Refuse an ``-f`` argument list that lost or reordered any file."""
    given = [args[i + 1] for i in range(0, len(args), 2) if args[i] == "-f"]
    if given != files:
        missing = [f for f in files if f not in given]
        raise OverlayError(
            f"-f list has {len(given)} files, expected {len(files)}; missing {missing}"
        )
    absent = [f for f in files if not Path(f).is_file()]
    if absent:
        raise OverlayError(f"compose files do not exist: {absent}")


def check_label(files: list[str], label: str) -> None:
    """The recreated container must report exactly the list it was given."""
    seen = split_label(label)
    if seen != files:
        lost = [f for f in files if f not in seen]
        raise OverlayError(
            f"container runs {len(seen)} compose files, expected {len(files)}; lost {lost}"
        )


def check_versions(before: dict, after: dict, role: str, version: str) -> list[str]:
    """Problems: another role's distribution changed, or ``role`` is not at ``version``."""
    problems = []
    for name, (dist, old) in sorted(before.items()):
        new = after.get(name, (dist, None))[1]
        if name == role:
            if version and new != version:
                problems.append(f"{name}: {dist} is {new}, expected {version}")
        elif new != old:
            problems.append(f"{name}: {dist} changed {old} -> {new} (not this role)")
    return problems


def install_role_file(
    overlays: Path, role: str, source: Path, stamp: str
) -> tuple[Path, Path | None]:
    """Copy ``source`` in as the role's file; keep the previous one beside it."""
    meta = json.loads(source.read_text(encoding="utf-8")).get("x-scitex-overlay") or {}
    if meta.get("role") != role:
        raise OverlayError(
            f"{source}: x-scitex-overlay.role is {meta.get('role')!r}, not {role!r}"
        )
    target = overlays / (role + SUFFIX)
    previous = None
    if target.exists():
        previous = overlays / f"{role}{SUFFIX}.prev-{stamp}"
        shutil.copy2(target, previous)
    shutil.copy2(source, target)
    role_meta(target)
    return target, previous


# ---------------------------------------------------------------- docker


def _run(cmd: list[str], **kw) -> str:
    done = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if done.returncode != 0:
        raise OverlayError(f"{' '.join(cmd[:4])}...: {done.stderr.strip()[-400:]}")
    return done.stdout


def label(container: str, key: str) -> str:
    return _run(
        [
            "docker",
            "inspect",
            container,
            "--format",
            '{{index .Config.Labels "%s"}}' % key,
        ]
    ).strip()


def health(container: str) -> str:
    return _run(
        ["docker", "inspect", "-f", "{{.State.Health.Status}}", container]
    ).strip()


def versions(container: str, overlays: Path) -> dict:
    """{role: (distribution, installed version)} for every role file."""
    dists = {}
    for path in role_files(overlays):
        meta = role_meta(path)
        if meta.get("distribution"):
            dists[meta["role"]] = meta["distribution"]
    code = (
        "import json,sys,importlib.metadata as m\n"
        "out={}\n"
        "for d in sys.argv[1:]:\n"
        "    try: out[d]=m.version(d)\n"
        "    except m.PackageNotFoundError: out[d]=None\n"
        "print(json.dumps(out))"
    )
    found = (
        json.loads(
            _run(["docker", "exec", container, "python", "-c", code, *dists.values()])
            .strip()
            .splitlines()[-1]
        )
        if dists
        else {}
    )
    return {role: (dist, found.get(dist)) for role, dist in dists.items()}


# ---------------------------------------------------------------- commands


def cmd_show(opts) -> int:
    overlays = Path(opts.overlays)
    files = compose_files(overlays)
    running = split_label(label(opts.container, LABEL_FILES))
    print(f"{len(files)} compose files ({len(files) - len(role_files(overlays))} base)")
    for path in role_files(overlays):
        meta = role_meta(path)
        print(
            f"  role {meta['role']}: {meta.get('distribution')} {meta.get('version')} ({path})"
        )
    print(
        "running container matches"
        if running == files
        else f"running container differs: {len(running)} files, lost {[f for f in files if f not in running]}"
    )
    return 0


def cmd_apply(opts) -> int:
    overlays = Path(opts.overlays)
    source = Path(opts.file).resolve()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(opts.lock, "a") as lock:
        _acquire(lock, opts)
        if health(opts.container) != "healthy":
            raise OverlayError(
                f"{opts.container} is not healthy: wait for the change in progress"
            )
        before = versions(opts.container, overlays)
        if opts.dry_run:
            print("dry run: would install", source, "as", opts.role)
            print(f"{len(compose_files(overlays))} files now; versions {before}")
            return 0
        target, previous = install_role_file(overlays, opts.role, source, stamp)
        files = compose_files(overlays)
        args = [a for f in files for a in ("-f", f)]
        check_complete(files, args)
        meta = role_meta(target)
        project = label(opts.container, LABEL_PROJECT)
        workdir = label(opts.container, LABEL_DIR)
        restore = f"cp -f {previous} {target}" if previous else f"rm -f {target}"
        with open(opts.rollback_log, "a", encoding="utf-8") as log:
            log.write(
                f"\n## {stamp} dev django overlay: {opts.role} -> {meta.get('distribution')} {meta.get('version')}"
                f" (deployment/dev/dev_django_overlays.py)\n"
                f"Files: {len(files)} compose files from {overlays}. Versions before: {json.dumps(before)}\n"
                f"Rollback: {restore}; python3 deployment/dev/dev_django_overlays.py recreate\n"
            )
        _recreate(opts, project, workdir, args)
        check_label(files, label(opts.container, LABEL_FILES))
        after = versions(opts.container, overlays)
        problems = check_versions(before, after, opts.role, meta.get("version", ""))
        status = (
            "applied"
            if not problems
            else "APPLIED WITH PROBLEMS: " + "; ".join(problems)
        )
        with open(opts.rollback_log, "a", encoding="utf-8") as log:
            log.write(
                f"- {status} {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}: {len(files)} files, "
                f"versions {json.dumps(after)}, {health(opts.container)}\n"
            )
        if problems:
            raise OverlayError("; ".join(problems))
        print(f"{opts.role} applied; {len(files)} compose files; versions {after}")
        return 0


def cmd_recreate(opts) -> int:
    """Recreate django from the files as they stand (a rollback's second step).

    No role changes, so no version may change; a container that is not
    healthy is allowed, since this is how one is put back.
    """
    overlays = Path(opts.overlays)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(opts.lock, "a") as lock:
        _acquire(lock, opts)
        files = compose_files(overlays)
        args = [a for f in files for a in ("-f", f)]
        check_complete(files, args)
        try:
            before = versions(opts.container, overlays)
        except OverlayError:
            before = {}
        with open(opts.rollback_log, "a", encoding="utf-8") as log:
            log.write(
                f"\n## {stamp} dev django overlay: recreate from {overlays} ({len(files)} files;"
                f" deployment/dev/dev_django_overlays.py)\nVersions before: {json.dumps(before)}\n"
            )
        _recreate(
            opts,
            label(opts.container, LABEL_PROJECT),
            label(opts.container, LABEL_DIR),
            args,
        )
        check_label(files, label(opts.container, LABEL_FILES))
        after = versions(opts.container, overlays)
        with open(opts.rollback_log, "a", encoding="utf-8") as log:
            log.write(
                f"- recreated {datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}: versions {json.dumps(after)},"
                f" {health(opts.container)}\n"
            )
        print(f"recreated; {len(files)} compose files; versions {after}")
        return 0


def _acquire(lock, opts) -> None:
    """Take the dev compose lock, waiting up to ``opts.lock_wait`` seconds."""
    deadline = time.monotonic() + opts.lock_wait
    while True:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() > deadline:
                raise OverlayError(
                    f"compose lock {opts.lock} still held after {opts.lock_wait}s"
                ) from None
            time.sleep(5)


def compose_up(project: str, workdir: str, args: list[str], service: str) -> list[str]:
    """The ``docker compose up`` that recreates ``service`` from exactly ``args``.

    ``--force-recreate``: when a new list binds exactly what the old one did
    (moving an overlay into a role file, say), compose sees no change, keeps
    the container, and its label still names the old files -- so the label
    check would fail on a container that was never rebuilt (dev, 2026-12-13).
    """
    return [
        "docker",
        "compose",
        "-p",
        project,
        "--project-directory",
        workdir,
        *args,
        "up",
        "-d",
        "--no-deps",
        "--no-build",
        "--force-recreate",
        "--wait",
        "--wait-timeout",
        "360",
        service,
    ]


def _recreate(opts, project: str, workdir: str, args: list[str]) -> None:
    _run(compose_up(project, workdir, args, opts.service), timeout=900)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    for key, value in DEFAULTS.items():
        parser.add_argument("--" + key.replace("_", "-"), dest=key, default=value)
    parser.add_argument("--lock-wait", type=int, default=1800)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("show")
    sub.add_parser("recreate")
    apply = sub.add_parser("apply")
    apply.add_argument("--role", required=True)
    apply.add_argument("--file", required=True)
    apply.add_argument("--dry-run", action="store_true")
    opts = parser.parse_args(argv)
    try:
        return {"show": cmd_show, "apply": cmd_apply, "recreate": cmd_recreate}[
            opts.command
        ](opts)
    except OverlayError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
