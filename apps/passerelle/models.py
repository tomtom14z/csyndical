"""Passerelle email : adresses de réponse uniques, mails envoyés et reçus, quarantaine."""
import secrets

from django.conf import settings
from django.db import models


class JetonReponse(models.Model):
    """Adresse de réponse propre à une personne et à une discussion : cs+r<jeton>@domaine."""

    membre = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    discussion = models.ForeignKey("discussions.Discussion", on_delete=models.CASCADE, related_name="+")
    jeton = models.CharField(max_length=16, unique=True)

    class Meta:
        unique_together = [("membre", "discussion")]

    @classmethod
    def pour(cls, membre, discussion):
        obj = cls.objects.filter(membre=membre, discussion=discussion).first()
        return obj or cls.objects.create(membre=membre, discussion=discussion, jeton=secrets.token_hex(6))


class MailSortant(models.Model):
    message_id = models.CharField(max_length=250, unique=True)
    membre = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    discussion = models.ForeignKey("discussions.Discussion", null=True, on_delete=models.SET_NULL, related_name="+")
    le = models.DateTimeField(auto_now_add=True)


class MailRecu(models.Model):
    TRAITE, QUARANTAINE, IGNORE = "traite", "quarantaine", "ignore"
    STATUTS = [(TRAITE, "Traité"), (QUARANTAINE, "À trier"), (IGNORE, "Ignoré")]

    message_id = models.CharField(max_length=250, unique=True)
    expediteur = models.CharField(max_length=250)
    destinataires = models.TextField(blank=True)
    sujet = models.CharField(max_length=400, blank=True)
    texte = models.TextField(blank=True, help_text="Texte d'origine, consultable si le nettoyage a coupé trop large")
    texte_nettoye = models.TextField(blank=True)
    recu_le = models.DateTimeField(auto_now_add=True)
    statut = models.CharField(max_length=12, choices=STATUTS, default=TRAITE)
    motif = models.CharField(max_length=200, blank=True)
    resultat = models.CharField(max_length=300, blank=True)
    pieces = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["-recu_le"]
