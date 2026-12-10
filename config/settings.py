"""Réglages de l'application du conseil syndical.

Tout ce qui est propre à une installation (domaine, adresses, secrets) vient
des variables d'environnement (fichier .env). Ce qui est propre à la résidence
(nom affiché, règles de vote...) se règle dans l'appli, modèle residence.Reglages.
"""
import os
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(name, default)


def env_bool(name, default=False):
    return env(name, str(default)).lower() in ("1", "true", "yes", "oui")


DEBUG = env_bool("DEBUG", False)
SECRET_KEY = env("SECRET_KEY", "dev-insecure-change-me" if DEBUG else None)
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY manquant dans l'environnement")

SITE_URL = env("SITE_URL", "http://localhost:8000").rstrip("/")
ALLOWED_HOSTS = [h.strip() for h in env("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [SITE_URL]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_htmx",
    "django_q",
    "apps.residence",
    "apps.accounts",
    "apps.discussions",
    "apps.votes",
    "apps.assistant",
    "apps.devis",
    "apps.syndic",
    "apps.passerelle",
    "apps.lettre",
    "apps.suivi",
    "apps.reunions",
    "apps.notifications",
    "apps.contrats",
    "apps.historique",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
    "django.contrib.auth.middleware.LoginRequiredMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.residence.context_processors.residence",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": dj_database_url.parse(
        env("DATABASE_URL", "postgres://cs:cs@localhost:5432/cs"), conn_max_age=60
    )
}

AUTH_USER_MODEL = "accounts.Membre"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.LienMagiqueBackend"]
LOGIN_URL = "connexion"
LOGIN_REDIRECT_URL = "accueil"

# Session longue sur l'appareil : 1 an.
SESSION_COOKIE_AGE = 60 * 60 * 24 * 365
# Essai à la maison sans HTTPS : HTTPS=0 dans le fichier .env
HTTPS = env_bool("HTTPS", not DEBUG)
SESSION_COOKIE_SECURE = HTTPS
CSRF_COOKIE_SECURE = HTTPS
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

LANGUAGE_CODE = "fr-fr"
TIME_ZONE = "Europe/Paris"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}
MEDIA_URL = "fichiers/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", BASE_DIR / "media"))

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Email (boîte du domaine). En développement, les mails s'affichent dans la console.
EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "cs@localhost")

# Pièces jointes : 20 Mo maximum (cahier des charges).
TAILLE_MAX_PIECE_JOINTE = int(env("TAILLE_MAX_PIECE_JOINTE_MO", "20")) * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024

# Relève des mails (IMAP) : une boîte qui reçoit l'adresse interne et l'adresse publique.
IMAP_HOST = env("IMAP_HOST", "")
IMAP_PORT = int(env("IMAP_PORT", "993"))
IMAP_USER = env("IMAP_USER", "")
IMAP_PASSWORD = env("IMAP_PASSWORD", "")
IMAP_DOSSIER = env("IMAP_DOSSIER", "INBOX")
# Transcription des réunions : chemin d'une fonction (fichier, nom) -> texte. Vide tant que le service n'est pas choisi.
TRANSCRIPTION_SERVICE = env("TRANSCRIPTION_SERVICE", "")

# Notifications sur l'appareil (clés créées par « python manage.py cles_notifications »)
VAPID_PUBLIC_KEY = env("VAPID_PUBLIC_KEY", "")
VAPID_PRIVATE_KEY = env("VAPID_PRIVATE_KEY", "")
VAPID_CONTACT = env("VAPID_CONTACT", "contact@example.invalid")

# Modèle local (Ollama), essayé en premier pour chaque tâche. Exemple : http://192.168.1.20:11434
ASSISTANT_LOCAL_URL = env("ASSISTANT_LOCAL_URL", "")
ASSISTANT_LOCAL_MODELE = env("ASSISTANT_LOCAL_MODELE", "")
ASSISTANT_LOCAL_CONTEXTE = int(env("ASSISTANT_LOCAL_CONTEXTE", "16384"))
ASSISTANT_LOCAL_IMAGES = env_bool("ASSISTANT_LOCAL_IMAGES", False)
# Passer toutes les tâches au modèle payant sans accord tâche par tâche (déconseillé)
ASSISTANT_PAYANT_SANS_CONFIRMATION = env_bool("ASSISTANT_PAYANT_SANS_CONFIRMATION", False)

# Assistant IA (API d'Anthropic)
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", "")
ASSISTANT_MODELE = env("ASSISTANT_MODELE", "claude-opus-5-5")
TAUX_USD_EUR = float(env("TAUX_USD_EUR", "0.92"))

# File de tâches : clôture des votes, relances, envois de mails.
Q_CLUSTER = {
    "name": "cs",
    "workers": 2,
    "timeout": 120,
    "retry": 300,
    "orm": "default",
    "catch_up": False,
}

LOGGING = {
    "version": 1,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
