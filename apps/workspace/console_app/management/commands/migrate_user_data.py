"""Move the Hub's user data out of anyone's home and give it to the compute uids.

Operator ruling 2026-12-22 (uid 3522, 1a). Dry run by default: prints what
would be copied and changed, changes nothing.

    # what would happen, in place (no copy): roots 0711, folders relabelled
    python manage.py migrate_user_data
    # copy the data folder to a new place and relabel the copy
    python manage.py migrate_user_data --to /srv/scitex-hub/data
    python manage.py migrate_user_data --to /srv/scitex-hub/data --apply

``--to`` is a path as THIS process sees it (inside the Django container, a
path mounted there). The source is never changed or removed. After the
copy, point the Hub at the new place (docs/development/
assistant-container-tools.md, "Where user data lives") and restart it.
Engine and modes: ``services/user_data_migration``, ``services/user_data_access``.
"""

from __future__ import annotations

from pathlib import Path

from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = (
        "Copy the Hub's data folder to --to (optional) and give every person's "
        "and organisation's folder to its compute uid. Dry run unless --apply."
    )

    def add_arguments(self, parser):
        from config.data_roots import orgs_data_root, users_data_root

        parser.add_argument(
            "--to",
            type=Path,
            default=None,
            help="New data folder (gets users/, organizations/ and the rest). "
            "Omit to relabel in place.",
        )
        parser.add_argument("--users-root", type=Path, default=users_data_root())
        parser.add_argument("--orgs-root", type=Path, default=orgs_data_root())
        parser.add_argument(
            "--apply", action="store_true", help="Carry it out (root only)."
        )

    def handle(self, *args, **opts):
        from apps.workspace.console_app.services import user_data_migration as mig

        users_root, orgs_root, to = opts["users_root"], opts["orgs_root"], opts["to"]
        try:
            p = mig.plan(users_root, orgs_root, to)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self._print_plan(p)
        if not opts["apply"]:
            self.stdout.write("\nDry run: nothing changed. Re-run with --apply.")
            return
        self.stdout.write("\nApplying:")
        try:
            failures = mig.apply(p, users_root, orgs_root, self.stdout.write)
        except PermissionError as exc:
            raise CommandError(str(exc)) from exc
        if failures:
            raise CommandError(f"{failures} folder(s) failed; see FAILED above")
        self._print_next(p, users_root, orgs_root)

    def _print_plan(self, p) -> None:
        w = self.stdout.write
        if p.target != p.source:
            w(f"Copy {p.source} -> {p.target} (the source stays as it is)")
            for name in p.extras:
                w(f"  copy {name}")
        else:
            w(f"In place: {p.source}")
        for line in p.roots:
            w(f"  root {line}")
        for line in p.warnings:
            w(self.style.WARNING(f"  WARNING {line}"))
        for f in p.owners:
            head = f"{f.kind} {f.name}"
            copy = f" (copy to {f.target}; planned on the source)" if f.copy else ""
            if f.error:
                w(self.style.ERROR(f"{head}: cannot plan: {f.error}"))
            elif f.uid is None:
                w(f"{head}: no compute identity{copy}: closed to others (2770); "
                  "its group is set at its first Workspace start")  # fmt: skip
            elif f.relabel is None:
                w(f"{head} (uid {f.uid}){copy}: the source belongs to another "
                  "uid; the copy is root's and is relabelled whole")  # fmt: skip
            else:
                w(f"{head} (uid {f.uid}){copy}: {f.relabel.summary()}")
                for rel, what in f.relabel.examples:
                    w(f"    {rel}: {what}")
                for rel, why in f.relabel.skipped_examples:
                    w(f"    left alone {rel}: {why}")

    def _print_next(self, p, users_root, orgs_root) -> None:
        if p.target == p.source:
            return
        w = self.stdout.write
        w("\nNext: point the Hub at the copy and restart it.")
        w(f"  The Hub must see {p.target} as its data folder: in a container,")
        w("  mount the copy's host folder where the old one was (dev compose:")
        w("  SCITEX_HUB_HOST_DATA_DIR); on a bare host set")
        w(f"  SCITEX_HUB_USER_DATA_ROOT={p.target / Path(users_root).name} and")
        w(f"  SCITEX_HUB_ORG_DATA_ROOT={p.target / Path(orgs_root).name}.")
        w("  SCITEX_HUB_SLURM_USER_DATA_ROOT / SCITEX_HUB_SLURM_ORG_DATA_ROOT:")
        w("  the copy's users/ and organizations/ as the compute nodes see them.")
        w(f"  Remove {p.source} once the Hub serves from the copy.")
