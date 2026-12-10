import os

os.environ.setdefault("DEBUG", "1")

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _reglages(settings, db):
    from django_q.conf import Conf

    Conf.SYNC = True
    settings.ASSISTANT_PAYANT_SANS_CONFIRMATION = True  # les tests simulent le modèle payant
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.STORAGES["staticfiles"]["BACKEND"] = "django.contrib.staticfiles.storage.StaticFilesStorage"


@pytest.fixture(autouse=True)
def _on_commit_immediat(monkeypatch):
    """Dans les tests, tout tourne dans une transaction : on exécute les « après validation » tout de suite."""
    from django.db import transaction

    monkeypatch.setattr(transaction, "on_commit", lambda f, using=None, robust=False: f())
