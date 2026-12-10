from django.apps import AppConfig


class LettreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.lettre"

    def ready(self):
        from . import services  # noqa: F401  (branche les réactions aux validations)
