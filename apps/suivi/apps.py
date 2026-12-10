from django.apps import AppConfig


class SuiviConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.suivi"

    def ready(self):
        from . import services  # noqa: F401  (branche les réactions)
