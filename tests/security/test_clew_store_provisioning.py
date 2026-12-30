"""A new owner's project opens in Clew with no hand-written store entry.

scitex-hub#1231: Clew answered 503 for every project whose owner was not
hand-listed in SCITEX_HUB_STORE_TENANT_SECRETS. With an administration
connection configured, the first authorized request now provisions the
owner's tenant and the project's scope, and later requests reuse them.

Real HTTP -> Clew worker -> PostgreSQL on an explicitly supplied disposable
local cluster (SCITEX_CLEW_TEST_ADMIN_DSN), synthetic users only:

python -m django test tests.security.test_clew_store_provisioning \
    --settings=tests.security.clew_store_settings --noinput
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from unittest import SkipTest
from urllib.parse import urlencode
from uuid import uuid4

import psycopg
from django.contrib.auth.models import User
from django.test import RequestFactory, TransactionTestCase, override_settings
from psycopg import sql
from scitex_dev.store import TenantScope

from apps.infra.project_app.models import (
    Project,
    ProjectMembership,
    ProjectStoreScope,
    ProjectStoreTenant,
)
from apps.infra.project_app.services.project_store import HubProjectStore


class ClewStoreProvisioningTest(TransactionTestCase):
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
        self.owner_role = "clew_test_owner_" + uuid4().hex[:12]
        self.admin.execute(
            sql.SQL("CREATE ROLE {} NOLOGIN NOBYPASSRLS").format(
                sql.Identifier(self.owner_role)
            )
        )
        self.addCleanup(self._drop_tenants)
        self.temporary = tempfile.TemporaryDirectory(prefix="clew-provision-test-")
        self.addCleanup(self.temporary.cleanup)
        self.owner = User.objects.create_user(username="clew-new-owner")
        self.other = User.objects.create_user(username="clew-stranger")
        (self.project,) = Project.objects.bulk_create(
            [Project(owner=self.owner, name="Fresh study", slug="fresh-study")]
        )
        self.root = (
            Path(self.temporary.name)
            / "data/users"
            / self.owner.username
            / "proj"
            / self.project.slug
        )
        self.root.mkdir(parents=True)
        override = override_settings(
            BASE_DIR=Path(self.temporary.name),
            SCITEX_STORE_TENANT_SECRETS="",
            SCITEX_STORE_OWNER=self.owner_role,
            SCITEX_STORE_PROVISIONER_SECRET=admin_dsn,
        )
        override.enable()
        self.addCleanup(override.disable)
        self.client.force_login(self.owner)

    def _drop_tenants(self):
        for tenant in ProjectStoreTenant.objects.all():
            scope = TenantScope(tenant.tenant_id)
            self.admin.execute(
                sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                    sql.Identifier(scope.namespace)
                )
            )
            # The login holds CONNECT on the store database now.
            if self.admin.execute(
                "SELECT 1 FROM pg_roles WHERE rolname=%s", (scope.principal,)
            ).fetchone():
                self.admin.execute(
                    sql.SQL("REVOKE ALL ON DATABASE {} FROM {}").format(
                        sql.Identifier(self.admin.info.dbname),
                        sql.Identifier(scope.principal),
                    )
                )
            self.admin.execute(
                sql.SQL("DROP ROLE IF EXISTS {}").format(
                    sql.Identifier(scope.principal)
                )
            )
        self.admin.execute(
            sql.SQL("DROP ROLE {}").format(sql.Identifier(self.owner_role))
        )

    def _revoke_tenant_logins(self, database):
        """REVOKE CONNECT from tenant logins that still exist (a test may drop them)."""
        for tenant in ProjectStoreTenant.objects.all():
            principal = TenantScope(tenant.tenant_id).principal
            if self.admin.execute(
                "SELECT 1 FROM pg_roles WHERE rolname=%s", (principal,)
            ).fetchone():
                self.admin.execute(
                    sql.SQL("REVOKE ALL ON DATABASE {} FROM {}").format(
                        sql.Identifier(database), sql.Identifier(principal)
                    )
                )

    def stats(self):
        return self.client.get(
            "/apps/clew/api/stats/",
            {"project": f"{self.owner.username}/{self.project.slug}"},
        )

    def test_first_request_of_an_unconfigured_owner_succeeds(self):
        # Arrange
        # (an owner nobody configured; a provisioner is configured)
        # Act
        response = self.stats()
        # Assert
        assert response.status_code == 200, response.content

    def test_first_request_provisions_one_tenant_and_one_scope(self):
        # Arrange
        # (nothing provisioned yet)
        # Act
        self.stats()
        # Assert
        assert (
            ProjectStoreTenant.objects.filter(owner=self.owner).count(),
            ProjectStoreScope.objects.filter(project=self.project).count(),
        ) == (1, 1)

    def test_the_scope_is_the_projects_own_clew_id(self):
        # Arrange
        id_file = self.root / ".scitex/clew/project-id"
        # Act
        self.stats()
        # Assert
        assert (
            ProjectStoreScope.objects.get(project=self.project).scope
            == id_file.read_text().strip()
        )

    def test_repeat_requests_reuse_the_tenant(self):
        # Arrange
        self.stats()
        first = ProjectStoreTenant.objects.get(owner=self.owner).tenant_id
        # Act
        response = self.stats()
        # Assert
        assert (response.status_code, ProjectStoreTenant.objects.get().tenant_id) == (
            200,
            first,
        )

    def test_the_tenant_login_is_unprivileged(self):
        # Arrange
        self.stats()
        scope = TenantScope(ProjectStoreTenant.objects.get().tenant_id)
        # Act
        flags = self.admin.execute(
            "SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls, rolcanlogin "
            "FROM pg_roles WHERE rolname=%s",
            (scope.principal,),
        ).fetchone()
        # Assert
        assert flags == (False, False, False, False, True)

    def test_the_stored_login_credential_is_encrypted(self):
        # Arrange
        self.stats()
        # Act
        tenant = ProjectStoreTenant.objects.get()
        # Assert
        assert TenantScope(tenant.tenant_id).principal not in tenant.dsn

    def test_provisioning_never_logs_the_credential(self):
        # Arrange
        logger = logging.getLogger()
        # Act
        with self.assertLogs(logger, level=logging.INFO) as captured:
            self.stats()
        # Assert
        password = psycopg.conninfo.conninfo_to_dict(
            ProjectStoreTenant.objects.get().get_dsn()
        )["password"]
        assert password not in "\n".join(captured.output)

    def test_a_stranger_provisions_nothing(self):
        # Arrange
        self.client.force_login(self.other)
        # Act
        response = self.stats()
        # Assert
        assert (response.status_code, ProjectStoreTenant.objects.count()) == (404, 0)

    def _member(self, permission_level):
        """``self.other`` in the project, signed in."""
        ProjectMembership.objects.create(
            project=self.project, user=self.other, permission_level=permission_level
        )
        self.client.force_login(self.other)

    def test_a_reader_writes_nothing_into_an_untouched_project(self):
        # Arrange
        self._member("read")
        # Act
        self.stats()
        # Assert
        assert list(self.root.rglob("*")) == []

    def test_a_reader_sees_the_records_of_a_project_that_has_its_id(self):
        # Arrange
        id_file = self.root / ".scitex/clew/project-id"
        id_file.parent.mkdir(parents=True)
        id_file.write_text("clew-" + uuid4().hex)
        self._member("read")
        # Act
        response = self.stats()
        # Assert
        assert response.status_code == 200, response.content

    def test_an_editor_sets_up_an_untouched_project(self):
        # Arrange
        self._member("write")
        # Act
        response = self.stats()
        # Assert
        assert response.status_code == 200, response.content

    def test_without_a_provisioner_an_unconfigured_owner_stays_unavailable(self):
        # Arrange
        unconfigured = override_settings(SCITEX_STORE_PROVISIONER_SECRET="")
        # Act
        with unconfigured:
            response = self.stats()
        # Assert
        assert response.status_code == 503

    def test_deprovisioning_removes_the_tenant_namespace_and_login(self):
        """Account deletion's store step, run by the configured provisioner.

        Measured on the dev hub 2026-12-05: with the NOINHERIT provisioner
        (HardenedStoreProvisioningTest, BootstrapScriptProvisioningTest) the
        DROP SCHEMA was refused with InsufficientPrivilege, so every account
        deletion stopped at the store step.
        """
        # Arrange
        from apps.infra.project_app.services.project_store_provisioning import (
            deprovision_tenant,
        )

        self.stats()
        scope = TenantScope(ProjectStoreTenant.objects.get().tenant_id)
        # Act
        removed = deprovision_tenant(scope.tenant_id)
        # Assert
        left = self.admin.execute(
            "SELECT (SELECT count(*) FROM pg_namespace WHERE nspname=%s), "
            "(SELECT count(*) FROM pg_roles WHERE rolname=%s)",
            (scope.namespace, scope.principal),
        ).fetchone()
        assert (removed, left) == (True, (0, 0))

    def test_a_hand_configured_mapping_still_wins(self):
        # Arrange
        self.stats()
        provisioned = ProjectStoreTenant.objects.get()
        entry = {
            str(self.owner.pk): {
                "tenant_id": str(provisioned.tenant_id),
                "dsn": provisioned.get_dsn(),
                "projects": {str(self.project.pk): "hand-configured-scope"},
            }
        }
        request = RequestFactory().get("/")
        request.user = self.owner
        # Act
        with override_settings(SCITEX_STORE_TENANT_SECRETS=json.dumps(entry)):
            access = HubProjectStore().store_access(
                f"{self.owner.username}/{self.project.slug}", request
            )
        # Assert
        assert access.project_scope == "hand-configured-scope"


class HardenedStoreProvisioningTest(ClewStoreProvisioningTest):
    """The same first request against a store database hardened like a deployment.

    PUBLIC has no CONNECT on the database, and the provisioner is a NOINHERIT,
    non-superuser login: CREATEROLE, CREATE and CONNECT WITH GRANT OPTION on
    the database, and the owner role only as something it may SET ROLE to. The
    dev hub runs this shape. Before the fix the first request failed: the
    schema grants ran without the owner's privileges, and the tenant login was
    refused with "permission denied for database".
    """

    def setUp(self):
        super().setUp()
        database = self.admin.info.dbname
        suffix = uuid4().hex[:12]
        provisioner = "clew_test_provisioner_" + suffix
        password = uuid4().hex
        for statement in (
            sql.SQL(
                "CREATE ROLE {} LOGIN NOINHERIT CREATEROLE NOSUPERUSER PASSWORD {}"
            ).format(sql.Identifier(provisioner), sql.Literal(password)),
            sql.SQL("GRANT {} TO {}").format(
                sql.Identifier(self.owner_role), sql.Identifier(provisioner)
            ),
            sql.SQL(
                "GRANT CREATE, CONNECT ON DATABASE {} TO {} WITH GRANT OPTION"
            ).format(sql.Identifier(database), sql.Identifier(provisioner)),
            sql.SQL("REVOKE CONNECT ON DATABASE {} FROM PUBLIC").format(
                sql.Identifier(database)
            ),
        ):
            self.admin.execute(statement)
        self.addCleanup(self._unharden, database, provisioner)
        # Same endpoint as the administration DSN, the provisioner's login; a
        # URL, the form StoreTarget accepts.
        selected = psycopg.conninfo.conninfo_to_dict(
            os.environ["SCITEX_CLEW_TEST_ADMIN_DSN"]
        )
        selected.pop("user", None)
        selected.pop("password", None)
        name = selected.pop("dbname", database)
        provisioner_dsn = (
            f"postgresql://{provisioner}:{password}@/{name}?{urlencode(selected)}"
        )
        override = override_settings(SCITEX_STORE_PROVISIONER_SECRET=provisioner_dsn)
        override.enable()
        self.addCleanup(override.disable)

    def _unharden(self, database, provisioner):
        self.admin.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO PUBLIC").format(
                sql.Identifier(database)
            )
        )
        self._revoke_tenant_logins(database)
        self.admin.execute(
            sql.SQL("REVOKE ALL ON DATABASE {} FROM {} CASCADE").format(
                sql.Identifier(database), sql.Identifier(provisioner)
            )
        )
        self.admin.execute(
            sql.SQL("DROP OWNED BY {}").format(sql.Identifier(provisioner))
        )
        self.admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(provisioner)))


class BootstrapScriptProvisioningTest(ClewStoreProvisioningTest):
    """The same first request, with roles made by the PROD bootstrap script.

    ``deployment/docker/docker_prod/clew-store/bootstrap.sh`` is what a
    production ``clew_store`` runs on first start. Running it here, against the
    disposable cluster, proves the roles and grants it creates are enough for
    provisioning and for the tenant login, rather than restating them by hand.
    It needs ``psql`` (the server's own client in production).
    """

    SCRIPT = (
        Path(__file__).resolve().parents[2]
        / "deployment/docker/docker_prod/clew-store/bootstrap.sh"
    )

    def setUp(self):
        super().setUp()
        import shutil
        import subprocess

        if shutil.which("psql") is None:
            raise SkipTest("bootstrap.sh needs the psql client on PATH")
        database = self.admin.info.dbname
        provisioner = "clew_test_bootstrap_" + uuid4().hex[:12]
        password = uuid4().hex
        selected = psycopg.conninfo.conninfo_to_dict(
            os.environ["SCITEX_CLEW_TEST_ADMIN_DSN"]
        )
        environment = {
            "PATH": os.environ["PATH"],
            "PGHOST": selected.get("host", ""),
            "PGPORT": str(selected.get("port", "")),
            "PGPASSWORD": selected.get("password", ""),
            "POSTGRES_USER": selected.get("user", ""),
            "POSTGRES_DB": database,
            "SCITEX_HUB_STORE_OWNER_ROLE": self.owner_role,
            "SCITEX_HUB_STORE_PROVISIONER_ROLE": provisioner,
            "SCITEX_HUB_STORE_PROVISIONER_PASSWORD": password,
        }
        self.addCleanup(self._unbootstrap, database, provisioner)
        completed = subprocess.run(
            ["sh", str(self.SCRIPT)],
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if completed.returncode != 0:
            self.fail(f"bootstrap.sh failed: {completed.stderr}")
        selected.pop("user", None)
        selected.pop("password", None)
        name = selected.pop("dbname", database)
        provisioner_dsn = (
            f"postgresql://{provisioner}:{password}@/{name}?{urlencode(selected)}"
        )
        override = override_settings(SCITEX_STORE_PROVISIONER_SECRET=provisioner_dsn)
        override.enable()
        self.addCleanup(override.disable)

    def _unbootstrap(self, database, provisioner):
        """Undo the script's database-wide hardening on the shared test cluster."""
        for statement in (
            sql.SQL("GRANT CONNECT, TEMPORARY ON DATABASE {} TO PUBLIC").format(
                sql.Identifier(database)
            ),
            sql.SQL("GRANT USAGE ON SCHEMA public TO PUBLIC"),
        ):
            self.admin.execute(statement)
        self._revoke_tenant_logins(database)
        if self.admin.execute(
            "SELECT 1 FROM pg_roles WHERE rolname=%s", (provisioner,)
        ).fetchone():
            self.admin.execute(
                sql.SQL("REVOKE ALL ON DATABASE {} FROM {} CASCADE").format(
                    sql.Identifier(database), sql.Identifier(provisioner)
                )
            )
            self.admin.execute(
                sql.SQL("DROP OWNED BY {}").format(sql.Identifier(provisioner))
            )
            self.admin.execute(
                sql.SQL("DROP ROLE {}").format(sql.Identifier(provisioner))
            )


class UnconfiguredStoreAccessTest(ClewStoreProvisioningTest):
    """No provisioner, no hand-configured tenant: refused clearly at the SDK seam.

    writer's editor compile maps this CapabilityUnavailable to its own
    "no claim store is configured for this project on this server" refusal.
    """

    def test_store_access_raises_capability_unavailable_with_a_clear_message(self):
        # Arrange
        from scitex_sdk.host import CapabilityUnavailable

        request = RequestFactory().get("/")
        request.user = self.owner
        unconfigured = override_settings(SCITEX_STORE_PROVISIONER_SECRET="")
        # Act
        with unconfigured, self.assertRaises(CapabilityUnavailable) as raised:
            HubProjectStore().store_access(
                f"{self.owner.username}/{self.project.slug}", request
            )
        # Assert
        assert str(raised.exception) == (
            "Clew records are not configured for this project yet"
        )
