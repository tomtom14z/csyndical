"""Prépare une installation : réglages de la résidence et tâches automatiques.

    python manage.py installer --nom "CS Amiraux Atlantique" --residence "Les Amiraux Atlantique"
"""
from django.core.management.base import BaseCommand
from django_q.models import Schedule

from apps.residence.models import Reglages

TACHES = [
    ("Clôture des votes", "apps.votes.services.cloturer_echeances", 5),
    ("Relances des votes", "apps.votes.services.relancer", 30),
]


class Command(BaseCommand):
    help = "Crée les réglages de la résidence et les tâches automatiques (sans rien écraser)."

    def add_arguments(self, parser):
        parser.add_argument("--nom", help="Nom affiché, par exemple « CS Amiraux Atlantique »")
        parser.add_argument("--residence", help="Nom de la résidence")
        parser.add_argument("--email-interne")
        parser.add_argument("--email-public")

    def handle(self, *args, **o):
        r = Reglages.actuels()
        for champ, cle in (("nom_affiche", "nom"), ("nom_residence", "residence"),
                           ("email_interne", "email_interne"), ("email_public", "email_public")):
            if o.get(cle):
                setattr(r, champ, o[cle])
        r.save()
        for nom, fonction, minutes in TACHES:
            Schedule.objects.update_or_create(
                name=nom, defaults={"func": fonction, "schedule_type": Schedule.MINUTES, "minutes": minutes,
                                    "repeats": -1})
        self.stdout.write(self.style.SUCCESS(f"Installation prête : {r.nom_affiche}"))
