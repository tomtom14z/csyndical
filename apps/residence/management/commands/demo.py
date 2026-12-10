"""Remplit une base de démonstration (jamais en production).

    python manage.py demo
"""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from apps.accounts.models import Membre
from apps.discussions.models import Discussion, Dossier, Message
from apps.residence.models import Reglages
from apps.votes import services
from apps.votes.models import Proposition


class Command(BaseCommand):
    help = "Données fictives pour essayer l'appli."

    def handle(self, *args, **o):
        if not settings.DEBUG:
            raise CommandError("Réservé au mode développement (DEBUG=1).")
        r = Reglages.actuels()
        r.nom_affiche, r.nom_residence = "CS Amiraux Atlantique", "Les Amiraux Atlantique"
        r.save()
        noms = [("Martine", "Leroy"), ("Gérard", "Morel"), ("Annie", "Faure"), ("Jean", "Roux"), ("Paul", "Blanc")]
        ms = []
        for i, (p, n) in enumerate(noms):
            m, _ = Membre.objects.get_or_create(email=f"{p.lower()}@exemple.fr", defaults={
                "prenom": p, "nom": n, "premiere_connexion_faite": True})
            ms.append(m)
        ms[0].est_president = ms[0].est_admin_technique = ms[0].is_superuser = True
        ms[0].save()
        ms[1].est_porte_parole = ms[1].est_admin_technique = True
        ms[1].save()
        toit, _ = Dossier.objects.get_or_create(titre="Toiture", defaults={"modele": "travaux"})
        asc, _ = Dossier.objects.get_or_create(titre="Ascenseur", defaults={"modele": "contrat"})
        d = Discussion.objects.create(titre="Fuite toiture bâtiment B", dossier=toit, auteur=ms[1])
        hier = timezone.now() - timedelta(days=1)
        for i, (a, t) in enumerate([
            (1, "Le couvreur est passé ce matin. Voici une vidéo qui explique bien le problème des solins : https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
            (0, "Merci Gérard ! Je regarde la vidéo ce soir."),
            (2, "Il nous faut un **deuxième devis** avant de voter."),
            (2, "Je peux contacter l'entreprise Durand, ils ont refait le toit du 14."),
        ]):
            Message.objects.create(discussion=d, auteur=ms[a], texte=t, cree_le=hier + timedelta(minutes=20 * i))
        Message.objects.create(discussion=d, auteur=ms[3], texte="D'accord avec Annie. Bonne journée à tous !")
        p = services.ouvrir(d, ms[2], "Toiture du bâtiment B : demander un second devis",
                            "Demander un second devis à l'entreprise Durand avant de choisir le couvreur. "
                            "Annie s'en charge.", Proposition.CONSENTEMENT, notifier=False)
        for m in ms[1:4]:
            services.voter(p, m, "accord")
        d2 = Discussion.objects.create(titre="Contrat d'entretien de l'ascenseur", dossier=asc, auteur=ms[0])
        Message.objects.create(discussion=d2, auteur=ms[0], texte="Le contrat arrive à échéance en mars.")
        p2 = services.ouvrir(d2, ms[0], "Ampoules LED dans le parking", "Remplacer les néons du parking par des LED.",
                             Proposition.SIMPLE, notifier=False)
        for m, c in zip(ms, ["pour", "pour", "pour", "contre"]):
            services.voter(p2, m, c)
        services.cloturer(p2)
        self.stdout.write(self.style.SUCCESS("Démo prête. Connexion : martine@exemple.fr (le lien s'affiche dans la console)."))
