"""Réglages propres à une résidence : rien n'est écrit en dur dans le code."""
from django.db import models


class Reglages(models.Model):
    """Réglages de l'installation (une seule ligne en base)."""

    nom_affiche = models.CharField("nom affiché", max_length=80, default="Conseil syndical")
    nom_residence = models.CharField("nom de la résidence", max_length=120, default="")
    email_interne = models.EmailField("adresse interne des membres", blank=True)
    email_public = models.EmailField("adresse publique pour le syndic", blank=True)
    email_syndic = models.EmailField("adresse du syndic", blank=True)
    nom_syndic = models.CharField("nom du syndic", max_length=120, blank=True)
    delai_relance_syndic_jours = models.PositiveSmallIntegerField("relance du syndic après (jours)", default=15)
    delai_validation_heures = models.PositiveSmallIntegerField("validation courte (heures)", default=72)
    date_limite_ag = models.DateField("date limite pour inscrire une question à l'AG", null=True, blank=True)
    date_ag = models.DateField("date de la prochaine AG", null=True, blank=True)
    delai_odj_syndic_jours = models.PositiveSmallIntegerField("ordre du jour envoyé au syndic (jours avant)", default=7)
    delai_vote_jours = models.PositiveSmallIntegerField("délai de vote par défaut (jours)", default=5)
    delai_urgence_heures = models.PositiveSmallIntegerField("délai en urgence (heures)", default=48)
    mandat_porte_parole_mois = models.PositiveSmallIntegerField("mandat du porte-parole (mois)", default=6)
    heures_calmes_debut = models.TimeField("début des heures calmes", default="21:00")
    heures_calmes_fin = models.TimeField("fin des heures calmes", default="08:00")
    # Assistant IA
    assistant_actif = models.BooleanField("assistant activé", default=True)
    taches_payantes = models.JSONField("tâches autorisées sur le modèle payant", default=list, blank=True)
    budget_ia_mensuel_eur = models.PositiveSmallIntegerField("budget mensuel de l'assistant (€)", default=15)
    alerte_budget_mois = models.CharField(max_length=7, blank=True, editable=False)
    # Seuils votés en AG (0 = pas de seuil)
    seuil_consultation_cs = models.PositiveIntegerField("seuil de consultation obligatoire du CS (€ TTC)", default=0)
    seuil_mise_en_concurrence = models.PositiveIntegerField("seuil de mise en concurrence obligatoire (€ TTC)",
                                                            default=0)

    class Meta:
        verbose_name = "réglages de la résidence"
        verbose_name_plural = "réglages de la résidence"

    def __str__(self):
        return self.nom_affiche

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def actuels(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class Journal(models.Model):
    """Journal des actions sensibles (sécurité, administration, votes)."""

    quand = models.DateTimeField(auto_now_add=True, db_index=True)
    qui = models.ForeignKey("accounts.Membre", null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=60)
    detail = models.TextField(blank=True)

    class Meta:
        ordering = ["-quand"]
        verbose_name = "entrée du journal"
        verbose_name_plural = "journal des actions"

    def __str__(self):
        return f"{self.quand:%d/%m/%Y %H:%M} {self.action}"

    @classmethod
    def noter(cls, qui, action, detail=""):
        return cls.objects.create(qui=qui if getattr(qui, "pk", None) else None, action=action, detail=detail)
