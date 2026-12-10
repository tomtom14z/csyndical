from django.apps import AppConfig


class HistoriqueConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.historique"
    verbose_name = "Import de l'historique"

    def ready(self):
        from . import services  # noqa: F401  (branche la publication après validation)
