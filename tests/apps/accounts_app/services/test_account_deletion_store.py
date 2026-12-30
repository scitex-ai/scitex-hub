"""Account deletion drops the user's Clew store tenant (namespace + login).

Runs against the test database's own PostgreSQL cluster as the provisioner:
a synthetic tenant role and namespace are created exactly as provisioning
names them (scitex_dev.store.TenantScope) and must be gone afterwards.
Skipped when the test database user may not create roles.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest import SkipTest
from urllib.parse import quote

import psycopg
from django.contrib.auth.models import User
from django.db import connection
from django.test import TestCase, override_settings
from psycopg import sql
from scitex_dev.store import TenantScope

from apps.infra.accounts_app.services.account_deletion import delete_user_account
from apps.infra.project_app.models import ProjectStoreTenant

from ._fake_gitea import FakeGitea


def _admin_dsn() -> str:
    s = connection.settings_dict
    return (
        f"postgresql://{quote(s['USER'], safe='')}:{quote(s['PASSWORD'], safe='')}"
        f"@{s['HOST'] or '127.0.0.1'}:{s['PORT'] or 5432}/{quote(s['NAME'], safe='')}"
    )


class StoreTenantDeprovisionTest(TestCase):
    def setUp(self):
        dsn = _admin_dsn()
        self.admin = psycopg.connect(dsn, autocommit=True)
        self.addCleanup(self.admin.close)
        can_create = self.admin.execute(
            "SELECT rolcreaterole OR rolsuper FROM pg_roles WHERE rolname=current_user"
        ).fetchone()[0]
        if not can_create:
            raise SkipTest("test database user cannot create roles")
        tmp = tempfile.TemporaryDirectory(prefix="account-deletion-store-")
        self.addCleanup(tmp.cleanup)
        gitea = FakeGitea().__enter__()
        self.addCleanup(gitea.__exit__, None, None, None)
        override = override_settings(
            BASE_DIR=Path(tmp.name),
            MEDIA_ROOT=str(Path(tmp.name) / "media"),
            USER_DATA_ROOT=None,
            GITEA_URL=gitea.url,
            GITEA_TOKEN="test-token",
            SCITEX_STORE_PROVISIONER_SECRET=dsn,
        )
        override.enable()
        self.addCleanup(override.disable)

        self.user = User.objects.create_user(username="store-leaver")
        tenant = ProjectStoreTenant(owner=self.user)
        tenant.set_dsn("")
        tenant.save()
        self.scope = TenantScope(tenant.tenant_id)
        self.admin.execute(
            sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOBYPASSRLS").format(
                sql.Identifier(self.scope.principal)
            )
        )
        self.admin.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                sql.Identifier(self.admin.info.dbname),
                sql.Identifier(self.scope.principal),
            )
        )
        self.admin.execute(
            sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.scope.namespace))
        )
        self.admin.execute(
            sql.SQL("CREATE TABLE {}.runs (id int)").format(
                sql.Identifier(self.scope.namespace)
            )
        )
        self.addCleanup(self._drop_leftovers)

    def _drop_leftovers(self):
        self.admin.execute(
            sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                sql.Identifier(self.scope.namespace)
            )
        )
        if self.admin.execute(
            "SELECT 1 FROM pg_roles WHERE rolname=%s", (self.scope.principal,)
        ).fetchone():
            self.admin.execute(
                sql.SQL("REVOKE ALL ON DATABASE {} FROM {}").format(
                    sql.Identifier(self.admin.info.dbname),
                    sql.Identifier(self.scope.principal),
                )
            )
            self.admin.execute(
                sql.SQL("DROP ROLE {}").format(sql.Identifier(self.scope.principal))
            )

    def test_tenant_namespace_and_login_are_dropped(self):
        # Arrange
        principal, namespace = self.scope.principal, self.scope.namespace
        # Act
        record = delete_user_account(self.user)
        # Assert
        assert (
            record.steps["clew_store"]["status"],
            self.admin.execute(
                "SELECT 1 FROM pg_roles WHERE rolname=%s", (principal,)
            ).fetchone(),
            self.admin.execute(
                "SELECT 1 FROM pg_namespace WHERE nspname=%s", (namespace,)
            ).fetchone(),
        ) == ("ok", None, None)
