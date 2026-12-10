"""Tableau de suivi : sujets émergents, phases et attendus des dossiers, actions et échéances."""
from django.conf import settings
from django.db import models

# Modèles de dossier (modifiables dans chaque dossier). Seule la phase « Décidé » exige un vote.
MODELES = {
    "travaux": [
        {"nom": "Constat", "attendus": ["Décrire le problème", "Photos du désordre"]},
        {"nom": "Devis", "attendus": ["Au moins deux devis", "Fiches de devis vérifiées"]},
        {"nom": "Décidé", "attendus": [], "decision": True},
        {"nom": "Travaux", "attendus": ["Date d'intervention fixée", "Suivi du chantier"]},
        {"nom": "Réception", "attendus": ["Travaux vérifiés", "Facture contrôlée"]},
        {"nom": "Terminé", "attendus": []},
    ],
    "contrat": [
        {"nom": "Analyse", "attendus": ["Contrat actuel lu", "Besoins listés"]},
        {"nom": "Mise en concurrence", "attendus": ["Offres reçues"]},
        {"nom": "Décidé", "attendus": [], "decision": True},
        {"nom": "Signature", "attendus": ["Contrat signé par le syndic"]},
        {"nom": "Suivi", "attendus": []},
    ],
    "sinistre": [
        {"nom": "Déclaration", "attendus": ["Sinistre déclaré par le syndic", "Photos"]},
        {"nom": "Expertise", "attendus": ["Rapport d'expertise reçu"]},
        {"nom": "Décidé", "attendus": [], "decision": True},
        {"nom": "Réparation", "attendus": ["Travaux faits"]},
        {"nom": "Clôture", "attendus": ["Indemnisation reçue"]},
    ],
    "question": [
        {"nom": "Question", "attendus": ["Question envoyée au syndic"]},
        {"nom": "Réponse", "attendus": ["Réponse reçue et discutée"]},
        {"nom": "Terminé", "attendus": []},
    ],
}
MODELES["autre"] = MODELES["question"]


class Attendu(models.Model):
    dossier = models.ForeignKey("discussions.Dossier", on_delete=models.CASCADE, related_name="attendus")
    phase = models.PositiveSmallIntegerField()
    texte = models.CharField(max_length=200)
    porteur = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    echeance = models.DateField(null=True, blank=True)
    fait_le = models.DateTimeField(null=True, blank=True)
    fait_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+")

    class Meta:
        ordering = ["phase", "pk"]


class Sujet(models.Model):
    """Ce qui émerge, en attente de tri."""

    SOURCES = [("message", "Message à traiter"), ("parking", "Noté en réunion"), ("signalement", "Signalement"),
               ("assistant", "Repéré par l'assistant"), ("import", "Historique"), ("autre", "Autre")]
    STATUTS = [("a_trier", "À trier"), ("rattache", "Rangé dans un dossier"), ("classe", "Classé sans suite")]
    titre = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    source = models.CharField(max_length=12, choices=SOURCES, default="autre")
    message = models.ForeignKey("discussions.Message", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    photo = models.ImageField(upload_to="signalements/", blank=True)
    lieu = models.CharField(max_length=120, blank=True)
    statut = models.CharField(max_length=10, choices=STATUTS, default="a_trier", db_index=True)
    motif = models.CharField("motif du classement", max_length=250, blank=True)
    dossier = models.ForeignKey("discussions.Dossier", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="sujets")
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-cree_le"]

    def __str__(self):
        return self.titre


class Action(models.Model):
    titre = models.CharField(max_length=250)
    porteur = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="actions")
    echeance = models.DateField(null=True, blank=True)
    dossier = models.ForeignKey("discussions.Dossier", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="actions")
    reunion = models.ForeignKey("reunions.Reunion", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="actions")
    faite_le = models.DateTimeField(null=True, blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    rappel_7j = models.BooleanField(default=False)
    rappel_1j = models.BooleanField(default=False)

    class Meta:
        ordering = ["faite_le", "echeance", "pk"]

    def __str__(self):
        return self.titre


def dossiers_et_phases():
    from apps.discussions.models import Dossier

    return [f"{d.titre} : {d.nom_phase}" for d in Dossier.objects.filter(archive=False) if d.phases]


class RapportAG(models.Model):
    """Brouillon du compte rendu d'activité du CS à l'assemblée générale, tiré du registre."""

    du = models.DateField()
    au = models.DateField()
    texte = models.TextField()
    cree_le = models.DateTimeField(auto_now_add=True)
    modifie_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["-cree_le"]
