from django.apps import AppConfig


class SyndicConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.syndic"

    def ready(self):
        from . import services  # noqa: F401  (branche les réactions aux validations)
