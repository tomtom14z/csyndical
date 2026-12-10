"""Ajoute un membre (le premier administrateur se crée ainsi).

    python manage.py ajouter_membre thomas@exemple.fr Thomas --nom Martin --admin
"""
from django.core.management.base import BaseCommand

from apps.accounts.models import Membre


class Command(BaseCommand):
    help = "Ajoute un membre du conseil syndical."

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("prenom")
        parser.add_argument("--nom", default="")
        parser.add_argument("--admin", action="store_true", help="Administrateur technique")
        parser.add_argument("--president", action="store_true")

    def handle(self, *args, **o):
        m, cree = Membre.objects.get_or_create(email=o["email"].lower(), defaults={"prenom": o["prenom"], "nom": o["nom"]})
        if cree:
            m.set_unusable_password()
        m.est_admin_technique = m.est_admin_technique or o["admin"]
        m.is_superuser = m.est_admin_technique
        m.est_president = m.est_president or o["president"]
        m.save()
        self.stdout.write(self.style.SUCCESS(f"{'Ajouté' if cree else 'Mis à jour'} : {m} <{m.email}>"))
