"""``migrate_tenant_stores`` adds a newly declared Clew field to every tenant.

2026-12-13: Clew 0.55 declared ``claims_rows.source_references``. Tenant
logins may not run DDL, so every store provisioned before the upgrade refused
to open and the Writer compile broke until the column was added by hand. The
deploy entrypoints now run this command as the provisioning identity before
serving.

Real PostgreSQL on an explicitly supplied disposable local cluster
(SCITEX_CLEW_TEST_ADMIN_DSN), synthetic users only. Two owners are provisioned
by the Hub's own code; the provisioner is a NOINHERIT, non-superuser login
that may only SET ROLE to the NOLOGIN owner, the shape a deployment runs:

python -m django test tests.security.test_tenant_store_migration \
    --settings=tests.security.clew_store_settings --noinput
"""

from __future__ import annotations

import os
import tempfile
from io import StringIO
from pathlib import Path
from unittest import SkipTest
from urllib.parse import urlencode
from uuid import uuid4

import psycopg
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import TransactionTestCase, override_settings
from psycopg import sql
from scitex_dev.store import TenantScope

from apps.infra.project_app.models import Project, ProjectStoreTenant
from apps.infra.project_app.services.project_store_provisioning import (
    provision_project_store,
)

TABLE, COLUMN = "claims_rows", "source_references"


class TenantStoreMigrationTest(TransactionTestCase):
    def setUp(self):
        admin_dsn = os.environ.get("SCITEX_CLEW_TEST_ADMIN_DSN")
        if not admin_dsn:
            raise SkipTest(
                "A disposable PostgreSQL cluster must be explicitly configured"
            )
        self.admin = psycopg.connect(admin_dsn, autocommit=True)
        self.addCleanup(self.admin.close)
        if int(self.admin.info.port) in {55432, 55433}:
            self.fail("Synthetic integration refuses the managed store ports")
        suffix = uuid4().hex[:12]
        self.owner_role = "clew_test_owner_" + suffix
        self.provisioner = "clew_test_migrator_" + suffix
        password = uuid4().hex
        database = self.admin.info.dbname
        for statement in (
            sql.SQL("CREATE ROLE {} NOLOGIN NOBYPASSRLS").format(
                sql.Identifier(self.owner_role)
            ),
            sql.SQL(
                "CREATE ROLE {} LOGIN NOINHERIT CREATEROLE NOSUPERUSER PASSWORD {}"
            ).format(sql.Identifier(self.provisioner), sql.Literal(password)),
            sql.SQL("GRANT {} TO {}").format(
                sql.Identifier(self.owner_role), sql.Identifier(self.provisioner)
            ),
            sql.SQL(
                "GRANT CREATE, CONNECT ON DATABASE {} TO {} WITH GRANT OPTION"
            ).format(sql.Identifier(database), sql.Identifier(self.provisioner)),
        ):
            self.admin.execute(statement)
        self.addCleanup(self._drop_roles, database)
        selected = psycopg.conninfo.conninfo_to_dict(admin_dsn)
        selected.pop("user", None)
        selected.pop("password", None)
        name = selected.pop("dbname", database)
        provisioner_dsn = (
            f"postgresql://{self.provisioner}:{password}@/{name}?{urlencode(selected)}"
        )
        self.temporary = tempfile.TemporaryDirectory(prefix="clew-migrate-test-")
        self.addCleanup(self.temporary.cleanup)
        override = override_settings(
            BASE_DIR=Path(self.temporary.name),
            SCITEX_STORE_TENANT_SECRETS={},
            SCITEX_STORE_OWNER=self.owner_role,
            SCITEX_STORE_PROVISIONER_SECRET=provisioner_dsn,
        )
        override.enable()
        self.addCleanup(override.disable)
        self.namespaces = [self._provision(f"migrate-owner-{i}") for i in (1, 2)]

    def _provision(self, username: str) -> str:
        owner = User.objects.create_user(username=username)
        (project,) = Project.objects.bulk_create(
            [Project(owner=owner, name="Study", slug="study")]
        )
        root = Path(self.temporary.name) / "data/users" / username / "proj/study"
        root.mkdir(parents=True)
        provision_project_store(project)
        return TenantScope(
            ProjectStoreTenant.objects.get(owner=owner).tenant_id
        ).namespace

    def _drop_roles(self, database):
        # The provisioner granted each tenant login CONNECT; revoking its own
        # privileges with CASCADE removes those grants, so the logins can go.
        self.admin.execute(
            sql.SQL("REVOKE ALL ON DATABASE {} FROM {} CASCADE").format(
                sql.Identifier(database), sql.Identifier(self.provisioner)
            )
        )
        for tenant in ProjectStoreTenant.objects.all():
            scope = TenantScope(tenant.tenant_id)
            self.admin.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                    sql.Identifier(scope.namespace)
                )
            )
            if self.admin.execute(
                "SELECT 1 FROM pg_roles WHERE rolname=%s", (scope.principal,)
            ).fetchone():
                self.admin.execute(
                    sql.SQL("REVOKE ALL ON DATABASE {} FROM {} CASCADE").format(
                        sql.Identifier(database), sql.Identifier(scope.principal)
                    )
                )
                self.admin.execute(
                    sql.SQL("DROP ROLE {}").format(sql.Identifier(scope.principal))
                )
        for role in (self.provisioner, self.owner_role):
            self.admin.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
            self.admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))

    def _age(self, namespace: str) -> None:
        """Make the store look provisioned by a Clew release before the field."""
        self.admin.execute(
            sql.SQL("ALTER TABLE {}.{} DROP COLUMN {}").format(
                sql.Identifier(namespace), sql.Identifier(TABLE), sql.Identifier(COLUMN)
            )
        )

    def _has_column(self, namespace: str) -> bool:
        return bool(
            self.admin.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_schema=%s "
                "AND table_name=%s AND column_name=%s",
                (namespace, TABLE, COLUMN),
            ).fetchone()
        )

    def _migrate(self, *args) -> tuple[str | None, str]:
        out = StringIO()
        try:
            call_command("migrate_tenant_stores", *args, stdout=out, stderr=StringIO())
        except CommandError as exc:
            return str(exc), out.getvalue()
        return None, out.getvalue()

    def test_the_missing_column_is_added_in_every_tenant(self):
        # Arrange
        for namespace in self.namespaces:
            self._age(namespace)
        # Act
        error, out = self._migrate()
        # Assert
        assert (error, [self._has_column(n) for n in self.namespaces]) == (
            None,
            [True, True],
        ), out

    def test_every_clew_store_of_every_tenant_is_visited(self):
        # Arrange
        expected = {
            (schema, namespace)
            for namespace in self.namespaces
            for schema in (
                "runs",
                "file_hashes",
                "verification_results",
                "session_parents",
                "claims",
            )
        }
        # Act
        _, out = self._migrate()
        # Assert
        visited = {
            (line.split()[1], line.split()[3].rstrip(":"))
            for line in out.splitlines()
            if line.split()[3].rstrip(":") in self.namespaces
        }
        assert visited == expected

    def test_current_stores_are_a_no_op(self):
        # Arrange
        # (freshly provisioned stores already carry every declared field)
        # Act
        error, out = self._migrate()
        # Assert
        mine = [
            line for line in out.splitlines() if any(n in line for n in self.namespaces)
        ]
        assert (error, {line.split()[0] for line in mine}) == (None, {"current"}), out

    def test_dry_run_changes_nothing(self):
        # Arrange
        self._age(self.namespaces[0])
        # Act
        self._migrate("--dry-run")
        # Assert
        assert self._has_column(self.namespaces[0]) is False

    def test_a_role_the_provisioner_cannot_become_fails_the_command(self):
        # Arrange
        self._age(self.namespaces[0])
        # Act
        with override_settings(SCITEX_STORE_OWNER="pg_monitor"):
            error, _ = self._migrate()
        # Assert
        assert error is not None and "could not be migrated" in error

    def test_without_the_owner_role_the_provisioner_cannot_alter(self):
        # Arrange
        self._age(self.namespaces[0])
        # Act
        with override_settings(SCITEX_STORE_OWNER=self.provisioner):
            error, _ = self._migrate()
        # Assert
        assert (error is not None, self._has_column(self.namespaces[0])) == (
            True,
            False,
        )
