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
    discussion = None
    if "m" in contexte:
        discussion = contexte["m"].discussion
    elif "p" in contexte:
        discussion = contexte["p"].discussion
    repondre_a = None
    if discussion is not None:
        from apps.passerelle.services import adresse_reponse
        repondre_a = adresse_reponse(membre, discussion)
    contexte["reponse_par_mail"] = bool(repondre_a)
    ctx = {"membre": membre, "reglages": reglages, "site_url": settings.SITE_URL, **contexte}
    texte = render_to_string(f"emails/{gabarit}.txt", ctx)
    html = render_to_string(f"emails/{gabarit}.html", ctx)
    if repere:
        sujet = f"{sujet} [{repere}]"
    expediteur = f"{reglages.nom_affiche} <{reglages.email_interne or settings.DEFAULT_FROM_EMAIL}>"
    from django.core.mail import make_msgid
    msgid = make_msgid(domain=(reglages.email_interne or "cs.invalid").split("@")[-1])
    mail = EmailMultiAlternatives(sujet, texte, expediteur, [membre.email], headers={"Message-ID": msgid})
    if repondre_a or reglages.email_interne:
        mail.reply_to = [repondre_a or reglages.email_interne]
    mail.attach_alternative(html, "text/html")
    mail.send()
    if discussion is not None:
        from apps.passerelle.models import MailSortant
        MailSortant.objects.get_or_create(message_id=msgid, defaults={"membre": membre, "discussion": discussion})
    log.info("Email « %s » envoyé à %s", sujet, membre.email)


EMAIL_SEULEMENT = {"connexion", "resume_quotidien", "envoi_hebdo", "alerte_budget", "push_en_panne",
                   "notification_secours"}


def programmer(membre, sujet, gabarit, contexte=None, repere=None, urgent=False):
    """Prévient un membre selon son réglage : email, téléphone, ou les deux (synchrone pendant les tests)."""
    contexte = contexte or {}
    if gabarit not in EMAIL_SEULEMENT and membre.notif_canal != "email":
        from apps.notifications.services import prevenir
        if prevenir(membre, sujet, gabarit, contexte, repere, urgent=urgent):
            return
    contexte.pop("mention", None)
    async_task(envoyer, membre.pk, sujet, gabarit, contexte, repere)


def envoyer_externe(destinataires, sujet, texte, expediteur=None, repondre_a=None, message_id=None,
                    en_reponse_a=None, html=None):
    """Mail vers l'extérieur (syndic, copropriétaires). Exécuté dans la file de tâches."""
    from django.core.mail import make_msgid

    reglages = Reglages.actuels()
    adresse = expediteur or reglages.email_public or settings.DEFAULT_FROM_EMAIL
    entetes = {"Message-ID": message_id or make_msgid(domain=adresse.split("@")[-1])}
    if en_reponse_a:
        entetes["In-Reply-To"] = en_reponse_a
        entetes["References"] = en_reponse_a
    mail = EmailMultiAlternatives(sujet, texte, f"{reglages.nom_affiche} <{adresse}>", list(destinataires),
                                  reply_to=[repondre_a or adresse], headers=entetes)
    if html:
        mail.attach_alternative(html, "text/html")
    mail.send()
    return entetes["Message-ID"]


def programmer_externe(*args, **kw):
    async_task(envoyer_externe, *args, **kw)
