from django.conf import settings
from django.db import models


class RequeteIA(models.Model):
    """Journal de l'assistant : qui, quoi, réponse, coût. Consultable par tous les membres."""

    quand = models.DateTimeField(auto_now_add=True, db_index=True)
    membre = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="+")
    fonction = models.CharField(max_length=40)
    demande = models.TextField(blank=True)
    reponse = models.TextField(blank=True)
    modele = models.CharField(max_length=60, blank=True)
    jetons_entree = models.PositiveIntegerField(default=0)
    jetons_sortie = models.PositiveIntegerField(default=0)
    cout_eur = models.DecimalField(max_digits=8, decimal_places=4, default=0)
    erreur = models.TextField(blank=True)
    ponctuel = models.BooleanField(default=False, help_text="Hors budget mensuel (import de l'historique)")

    class Meta:
        ordering = ["-quand"]
