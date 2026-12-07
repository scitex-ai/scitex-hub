from django.apps import AppConfig


class ProjectAppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.infra.project_app"
    verbose_name = "Project Management"

    def ready(self):
        """Initialize the app when Django starts."""
        # Import signals to register them
        from . import signals

        # Review tickets run on scitex-agentic-journal's open-review domain:
        # refuse to start against a leaf that does not offer the contract
        # version this hub code was written for (released independently).
        from .services.review_tickets import check_contract

        check_contract()
