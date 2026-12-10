"""Notifications sur le téléphone ou l'ordinateur (Web Push, sans service payant)."""
from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models


class Abonnement(models.Model):
    """Un appareil d'un membre qui a accepté les notifications."""

    membre = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="abonnements_push")
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    appareil = models.CharField(max_length=200, blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    actif = models.BooleanField(default=True)
    echecs = models.PositiveSmallIntegerField(default=0)

    def __str__(self):
        return f"{self.membre} — {self.appareil or 'appareil'}"

    def info(self):
        return {"endpoint": self.endpoint, "keys": {"p256dh": self.p256dh, "auth": self.auth}}


class Notification(models.Model):
    membre = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    titre = models.CharField(max_length=200)
    url = models.CharField(max_length=300, default="/")
    cree_le = models.DateTimeField(auto_now_add=True)
    prevue_pour = models.DateTimeField(help_text="Décalée après les heures calmes")
    envoyee_le = models.DateTimeField(null=True, blank=True)
    ouverte_le = models.DateTimeField(null=True, blank=True)
    # Email de rattrapage : préparé, envoyé seulement si la notification n'est pas ouverte à temps
    email_gabarit = models.CharField(max_length=60, blank=True)
    email_sujet = models.CharField(max_length=250, blank=True)
    email_contexte = models.JSONField(default=dict, blank=True, encoder=DjangoJSONEncoder)
    email_repere = models.CharField(max_length=30, blank=True)
    email_avant = models.DateTimeField(null=True, blank=True)
    email_traite = models.BooleanField(default=False)

    class Meta:
        ordering = ["-cree_le"]
