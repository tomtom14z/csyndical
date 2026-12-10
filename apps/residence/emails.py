"""Envoi des emails de l'appli (gros texte, version texte brut, lien de réglages)."""
import logging

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django_q.tasks import async_task

from .models import Reglages

log = logging.getLogger(__name__)


def envoyer(membre_id, sujet, gabarit, contexte=None, repere=None):
    """Prépare et envoie un email (exécuté dans la file de tâches)."""
    from apps.accounts.models import Membre

    membre = Membre.objects.filter(pk=membre_id, is_active=True).first()
    if membre is None:
        return
    reglages = Reglages.actuels()
    contexte = dict(contexte or {})
    if "proposition_id" in contexte:
        from apps.votes.models import Proposition
        contexte["p"] = Proposition.objects.select_related("discussion__dossier", "auteur").get(
            pk=contexte["proposition_id"])
    if "message_id" in contexte:
        from apps.discussions.models import Message
        m = Message.objects.select_related("discussion__dossier", "auteur").get(pk=contexte["message_id"])
        contexte["m"] = m
        contexte["precedents"] = list(m.discussion.messages.filter(cree_le__lt=m.cree_le, retire_le__isnull=True)
                                      .select_related("auteur").order_by("-cree_le")[:3])[::-1]
    ctx = {"membre": membre, "reglages": reglages, "site_url": settings.SITE_URL, **contexte}
    texte = render_to_string(f"emails/{gabarit}.txt", ctx)
    html = render_to_string(f"emails/{gabarit}.html", ctx)
    if repere:
        sujet = f"{sujet} [{repere}]"
    expediteur = f"{reglages.nom_affiche} <{reglages.email_interne or settings.DEFAULT_FROM_EMAIL}>"
    mail = EmailMultiAlternatives(sujet, texte, expediteur, [membre.email])
    if reglages.email_interne:
        mail.reply_to = [reglages.email_interne]
    mail.attach_alternative(html, "text/html")
    mail.send()
    log.info("Email « %s » envoyé à %s", sujet, membre.email)


def programmer(membre, sujet, gabarit, contexte=None, repere=None):
    """Met l'envoi dans la file de tâches (synchrone pendant les tests)."""
    async_task(envoyer, membre.pk, sujet, gabarit, contexte or {}, repere)
