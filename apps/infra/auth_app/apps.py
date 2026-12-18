from django.apps import AppConfig


class AuthAppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.infra.auth_app"
    verbose_name = "Auth"

    def ready(self):
        """Initialize the app when Django starts."""
        # Side-effect imports that register receivers (each carries a
        # dispatch_uid so a double import cannot double-fire):
        # - signals: profile creation, Gitea cleanup and login history;
        # - mfa_policy: counts TOTP enrolment as the session's MFA step (staff
        #   two-factor policy);
        # - account_linking.signals: the allauth ``user_logged_in`` receiver
        #   that records linked identities.
        from apps.infra.auth_app import mfa_policy  # noqa: F401
        from apps.infra.auth_app import signals as _auth_signals  # noqa: F401
        # Failed sign-in counting (receivers carry dispatch_uids).
        from apps.infra.auth_app import login_throttle  # noqa: F401
        from apps.infra.auth_app.account_linking import signals  # noqa: F401

        _connect_connector_usage()


def _connect_connector_usage() -> None:
    """A token issued to a self-registered MCP connector client keeps it alive.

    (auth_app.oauth_connectors: clients unused for 30 days expire.)
    """
    from oauth2_provider.signals import app_authorized

    from apps.infra.auth_app.oauth_connectors import checks  # noqa: F401
    from apps.infra.auth_app.oauth_connectors.service import mark_used

    app_authorized.connect(mark_used, dispatch_uid="oauth-connectors-mark-used")
