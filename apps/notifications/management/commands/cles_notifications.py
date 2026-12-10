"""Crée les clés des notifications sur l'appareil, à recopier dans le fichier .env (une seule fois)."""
from django.core.management.base import BaseCommand

from apps.notifications.services import generer_cles


class Command(BaseCommand):
    help = "Affiche une nouvelle paire de clés VAPID pour le fichier .env"

    def handle(self, *args, **o):
        publique, privee = generer_cles()
        self.stdout.write(f"VAPID_PUBLIC_KEY={publique}\nVAPID_PRIVATE_KEY={privee}")
