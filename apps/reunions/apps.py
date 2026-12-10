from django.apps import AppConfig


class ReunionsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.reunions"

    def ready(self):
        from . import services  # noqa: F401  (branche les réactions)
