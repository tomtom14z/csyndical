"""Prépare une installation : réglages de la résidence et tâches automatiques.

    python manage.py installer --nom "CS Amiraux Atlantique" --residence "Les Amiraux Atlantique"
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone
from django_q.models import Schedule

from apps.residence.models import Reglages

TACHES = [
    # (nom, fonction, type, minutes, heure du premier passage)
    ("Clôture des votes", "apps.votes.services.cloturer_echeances", "I", 5, None),
    ("Relances des votes", "apps.votes.services.relancer", "I", 30, None),
    ("Relève des mails", "apps.passerelle.services.relever", "I", 3, None),
    ("Notifications en attente", "apps.notifications.services.traiter_en_attente", "I", 5, None),
    ("Résumé quotidien", "apps.passerelle.resume.resume_quotidien", "D", None, 18),
    ("Relances du syndic proposées", "apps.syndic.services.proposer_relances", "D", None, 9),
    ("Rappel de l'envoi hebdomadaire au syndic", "apps.syndic.services.rappel_envoi_hebdomadaire", "W", None, 9),
    ("Lettre trimestrielle", "apps.lettre.services.lettre_trimestrielle", "D", None, 10),
    ("Alertes des contrats", "apps.contrats.services.alertes_contrats", "D", None, 8),
    ("Rappels des choses à faire", "apps.suivi.services.rappels_echeances", "D", None, 8),
    ("Rappel de l'ordre du jour au syndic", "apps.reunions.services.rappel_odj", "D", None, 9),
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
        demain = timezone.localtime() + timedelta(days=1)
        for nom, fonction, type_, minutes, heure in TACHES:
            valeurs = {"func": fonction, "repeats": -1}
            if type_ == "I":
                valeurs.update(schedule_type=Schedule.MINUTES, minutes=minutes)
            else:
                valeurs.update(schedule_type=Schedule.DAILY if type_ == "D" else Schedule.WEEKLY,
                               next_run=demain.replace(hour=heure, minute=0, second=0))
            Schedule.objects.update_or_create(name=nom, defaults=valeurs)
        self.stdout.write(self.style.SUCCESS(f"Installation prête : {r.nom_affiche}"))
