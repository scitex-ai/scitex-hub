import threading

from django.apps import AppConfig


class LlmAppConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.infra.llm_app"
    verbose_name = "LLM Integration"

    def ready(self):
        """Close the SDK's own chat, then pre-warm the provider/model cache."""
        from apps.infra.llm_app import limited_emails
        from apps.infra.llm_app.assistant.destinations import (
            log_configuration_problem,
        )
        from apps.infra.llm_app.assistant.sdk_guard import close_sdk_chat

        close_sdk_chat()
        limited_emails.connect()
        log_configuration_problem()
        thread = threading.Thread(
            target=self._prewarm_providers,
            daemon=True,
            name="llm-prewarm",
        )
        thread.start()
        self._discover_skills()
        # Import for its @register side effect: the skill-route check must be
        # registered AFTER discovery, so it sees every skill that was loaded.
        from apps.infra.llm_app import checks  # noqa: F401

    def _discover_skills(self):
        """Auto-discover skill.py from all installed apps."""
        import importlib
        import logging

        from django.apps import apps as django_apps

        logger = logging.getLogger(__name__)

        from apps.infra.llm_app.skills.registry import DuplicateSkillError

        for app_config in django_apps.get_app_configs():
            module_name = f"{app_config.name}.skill"
            try:
                importlib.import_module(module_name)
                logger.debug(f"Loaded skill from {module_name}")
            except ImportError:
                pass  # App doesn't have a skill.py, that's fine
            except DuplicateSkillError:
                # Two apps claiming one app_name means one of them is silently
                # missing from the assistant's map. Downgrading that to a log
                # line is how it went unnoticed; let it stop the boot.
                raise
            except Exception as e:
                logger.warning(f"Error loading skill from {module_name}: {e}")

    @staticmethod
    def _prewarm_providers():
        try:
            from apps.infra.llm_app.utils import get_all_providers_cached

            get_all_providers_cached()
        except Exception:
            pass  # Non-critical: page will still work, just slow on first hit
