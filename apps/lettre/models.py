"""Lettre aux copropriétaires : préparée par l'assistant, corrigée et validée par le CS (72 h)."""
import secrets

from django.conf import settings
from django.db import models
from django.urls import reverse


class Coproprietaire(models.Model):
    """Destinataire de la lettre seulement : pas de compte, aucun accès aux discussions."""

    nom = models.CharField(max_length=120, blank=True)
    email = models.EmailField(unique=True)
    lot = models.CharField("lot ou appartement", max_length=40, blank=True)
    desinscrit_le = models.DateTimeField(null=True, blank=True)
    jeton = models.CharField(max_length=64, unique=True, default=secrets.token_urlsafe)

    class Meta:
        ordering = ["nom", "email"]
        verbose_name = "copropriétaire (lettre)"
        verbose_name_plural = "copropriétaires (lettre)"

    def __str__(self):
        return self.nom or self.email


class Lettre(models.Model):
    BROUILLON, VALIDATION, VALIDEE, ENVOYEE = "brouillon", "validation", "validee", "envoyee"
    STATUTS = [(BROUILLON, "Brouillon à corriger"), (VALIDATION, "En validation"), (VALIDEE, "Validée, prête"),
               (ENVOYEE, "Envoyée")]
    titre = models.CharField(max_length=160)
    avant_ag = models.BooleanField(default=False)
    texte = models.TextField()
    statut = models.CharField(max_length=12, choices=STATUTS, default=BROUILLON)
    cree_le = models.DateTimeField(auto_now_add=True)
    validation = models.ForeignKey("votes.Proposition", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    envoyee_le = models.DateTimeField(null=True, blank=True)
    envoyee_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    nb_destinataires = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-cree_le"]

    def __str__(self):
        return self.titre

    def get_absolute_url(self):
        return reverse("lettre", args=[self.pk])


class VersionLettre(models.Model):
    lettre = models.ForeignKey(Lettre, on_delete=models.CASCADE, related_name="versions")
    texte = models.TextField()
    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-le"]
