"""Bring every tenant's Clew stores up to the installed Clew schema.

A Clew release can declare a new store field (0.55 added
``claims_rows.source_references``). Tenant logins may not run DDL, so since
scitex-dev 0.72 a store missing a declared column refuses to open with
``StoreSchemaOutdatedError`` until its owner adds it. This command is that
owner step: the deploy entrypoints run it once per boot, after the packages
are installed and ``manage.py migrate`` has run, and before request workers
start. It connects with the provisioning identity
(``SCITEX_HUB_STORE_PROVISIONER_DSN``), acts as the NOLOGIN owner role
(``SCITEX_HUB_STORE_OWNER_ROLE``), and visits every namespace holding a Clew
store. A store that is already current is left untouched, so a boot with
nothing new is a no-op.

Any store that cannot be migrated makes the command exit non-zero, which
aborts the entrypoint: the deploy fails instead of serving pages that break
on first use. Output names schemas and namespaces only, never a credential.

    python manage.py migrate_tenant_stores
    python manage.py migrate_tenant_stores --dry-run
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from apps.infra.project_app.services.project_store_provisioning import (
    migrate_tenant_stores,
    provisioning_configured,
)


class Command(BaseCommand):
    help = "Add newly declared Clew fields to every tenant store, as their owner."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report what each store lacks; change nothing.",
        )

    def handle(self, *args, **options):
        if not provisioning_configured():
            # No provisioning identity means this deployment provisions no
            # tenant stores (local runs, CI); there is nothing it could migrate.
            self.stderr.write(
                "migrate_tenant_stores: SCITEX_HUB_STORE_PROVISIONER_DSN is not "
                "set; no tenant stores to migrate."
            )
            return
        try:
            results = migrate_tenant_stores(dry_run=options["dry_run"])
        except Exception as exc:  # noqa: BLE001 - re-raised as the exit status
            raise CommandError(
                f"tenant store migration failed: {type(exc).__name__}: {exc}"
            ) from exc
        for result in results:
            self.stdout.write(result.describe())
        if not results:
            self.stdout.write("no tenant stores found")
        failed = [result for result in results if not result.ok]
        if failed:
            raise CommandError(
                f"{len(failed)} of {len(results)} tenant store(s) could not be "
                "migrated; request workers would fail on them. Fix and redeploy."
            )
