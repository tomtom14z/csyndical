"""Affiche un lien de connexion pour un membre (utile pour un essai sans boîte mail configurée).

    python manage.py lien_connexion thomas@exemple.fr
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.urls import reverse

from apps.accounts.models import JetonConnexion, Membre


class Command(BaseCommand):
    help = "Affiche un lien de connexion (valable 20 minutes, une seule fois)"

    def add_arguments(self, parser):
        parser.add_argument("email")

    def handle(self, *args, email, **o):
        membre = Membre.objects.filter(email=email.lower(), is_active=True).first()
        if not membre:
            raise CommandError("Aucun membre actif avec cette adresse (voir « ajouter_membre »).")
        _, jeton, code = JetonConnexion.creer(membre)
        self.stdout.write(f"{settings.SITE_URL}{reverse('lien_magique', args=[jeton])}\nOu le code : {code}")
