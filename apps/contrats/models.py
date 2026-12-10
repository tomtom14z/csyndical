"""Contrats qui reviennent chaque année : ascenseur, ménage, assurance…"""
import calendar
from datetime import date

from django.conf import settings
from django.db import models
from django.urls import reverse


def ajouter_mois(jour, mois):
    m = jour.month - 1 + mois
    annee, m = jour.year + m // 12, m % 12 + 1
    return date(annee, m, min(jour.day, calendar.monthrange(annee, m)[1]))


class Contrat(models.Model):
    objet = models.CharField("de quoi s'agit-il", max_length=160, help_text="Par exemple : entretien de l'ascenseur")
    prestataire = models.ForeignKey("devis.Prestataire", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="contrats")
    dossier = models.ForeignKey("discussions.Dossier", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="contrats")
    debut = models.DateField("début", null=True, blank=True)
    echeance = models.DateField("fin de la période en cours")
    duree_mois = models.PositiveSmallIntegerField("durée d'une période (mois)", default=12)
    reconduction_tacite = models.BooleanField("se renouvelle tout seul", default=True)
    preavis_mois = models.PositiveSmallIntegerField("préavis pour résilier (mois)", default=3)
    montant_annuel = models.DecimalField("montant par an (€ TTC)", max_digits=10, decimal_places=2, null=True,
                                         blank=True)
    revision = models.CharField("révision des prix", max_length=250, blank=True,
                                help_text="Par exemple : indexé chaque année sur l'indice BT01")
    document = models.ForeignKey("devis.Document", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+", verbose_name="contrat signé (bibliothèque)")
    notes = models.TextField(blank=True)
    actif = models.BooleanField(default=True)
    alerte_90j = models.BooleanField(default=False, editable=False)
    alerte_30j = models.BooleanField(default=False, editable=False)
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["echeance"]

    def __str__(self):
        return self.objet

    def get_absolute_url(self):
        return reverse("contrat", args=[self.pk])

    @property
    def limite_resiliation(self):
        """Dernier jour pour envoyer la résiliation (le syndic doit la recevoir avant)."""
        return ajouter_mois(self.echeance, -self.preavis_mois)


class Prix(models.Model):
    """Historique des montants, pour suivre les hausses."""

    contrat = models.ForeignKey(Contrat, on_delete=models.CASCADE, related_name="prix")
    depuis = models.DateField()
    montant_annuel = models.DecimalField(max_digits=10, decimal_places=2)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-depuis"]
