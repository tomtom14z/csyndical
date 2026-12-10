"""Import de l'historique : tout reste « à vérifier » tant que les membres ne l'ont pas validé.

Les mails bruts ne sont jamais publiés : leur texte nettoyé sert seulement à l'assistant,
et il est effacé dès que le dossier correspondant est publié ou écarté.
"""
from django.conf import settings
from django.db import models
from django.urls import reverse


class Import(models.Model):
    PREPARE, ANALYSE, A_VERIFIER, TERMINE = "prepare", "analyse", "a_verifier", "termine"
    STATUTS = [(PREPARE, "Prêt à analyser"), (ANALYSE, "Analyse en cours"), (A_VERIFIER, "À vérifier"),
               (TERMINE, "Terminé")]

    source = models.CharField(max_length=250)
    cree_le = models.DateTimeField(auto_now_add=True)
    statut = models.CharField(max_length=12, choices=STATUTS, default=PREPARE)
    nb_mails = models.PositiveIntegerField(default=0)
    estimation_eur = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    budget_eur = models.DecimalField("budget accepté (€)", max_digits=8, decimal_places=2, default=0)
    lance_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    erreur = models.TextField(blank=True)

    class Meta:
        ordering = ["-cree_le"]

    def __str__(self):
        return f"Import du {self.cree_le:%d/%m/%Y} ({self.source})"


class Lot(models.Model):
    """Un dossier reconstitué, à vérifier puis à valider par les membres."""

    A_VERIFIER, VALIDATION, PUBLIE, ECARTE = "a_verifier", "validation", "publie", "ecarte"
    STATUTS = [(A_VERIFIER, "À vérifier"), (VALIDATION, "En validation"), (PUBLIE, "Publié"), (ECARTE, "Écarté")]

    origine = models.ForeignKey(Import, on_delete=models.CASCADE, related_name="lots")
    titre = models.CharField("dossier", max_length=120)
    dossier = models.ForeignKey("discussions.Dossier", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+", help_text="Dossier existant où publier (sinon il est créé)")
    synthese = models.TextField(blank=True)
    debut = models.DateField(null=True, blank=True)
    fin = models.DateField(null=True, blank=True)
    statut = models.CharField(max_length=12, choices=STATUTS, default=A_VERIFIER, db_index=True)
    validation = models.ForeignKey("votes.Proposition", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    publie_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["titre"]

    def __str__(self):
        return self.titre

    def get_absolute_url(self):
        return reverse("historique_lot", args=[self.pk])


class Conversation(models.Model):
    origine = models.ForeignKey(Import, on_delete=models.CASCADE, related_name="conversations")
    lot = models.ForeignKey(Lot, null=True, blank=True, on_delete=models.SET_NULL, related_name="conversations")
    sujet = models.CharField(max_length=250)
    participants = models.CharField(max_length=500, blank=True)
    debut = models.DateTimeField(null=True, blank=True)
    fin = models.DateTimeField(null=True, blank=True)
    nb_mails = models.PositiveIntegerField(default=0)
    avec_syndic = models.BooleanField(default=False)
    texte = models.TextField(blank=True, help_text="Texte nettoyé, interne, effacé après publication")
    ecartee = models.BooleanField(default=False, help_text="Personnel ou hors sujet")

    class Meta:
        ordering = ["debut"]


class Element(models.Model):
    """Ce que l'assistant a retrouvé dans un lot : décision, échange avec le syndic, sujet en suspens."""

    DECISION, QUESTION, SUJET = "decision", "question", "sujet"
    TYPES = [(DECISION, "Décision retrouvée"), (QUESTION, "Échange avec le syndic"), (SUJET, "Sujet en suspens")]

    lot = models.ForeignKey(Lot, on_delete=models.CASCADE, related_name="elements")
    type = models.CharField(max_length=10, choices=TYPES)
    date = models.DateField(null=True, blank=True)
    titre = models.CharField(max_length=250)
    texte = models.TextField(blank=True)
    details = models.JSONField(default=dict, blank=True)
    garde = models.BooleanField(default=True)

    class Meta:
        ordering = ["type", "date", "pk"]


class PieceImportee(models.Model):
    """Pièce jointe ou document importé, en attente de rangement dans la bibliothèque."""

    origine = models.ForeignKey(Import, on_delete=models.CASCADE, related_name="pieces")
    lot = models.ForeignKey(Lot, null=True, blank=True, on_delete=models.SET_NULL, related_name="pieces")
    conversation = models.ForeignKey(Conversation, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name="pieces")
    fichier = models.FileField(upload_to="historique/")
    nom = models.CharField(max_length=250)
    type_mime = models.CharField(max_length=100, blank=True)
    date = models.DateField(null=True, blank=True)
    empreinte = models.CharField(max_length=64, db_index=True)
    statut = models.CharField(max_length=10, default="a_ranger",
                              choices=[("a_ranger", "À ranger"), ("range", "Rangé"), ("ecarte", "Écarté")])


class DecisionHistorique(models.Model):
    """Décision reconstituée à partir des archives : numérotation distincte (H-2024-003), jamais modifiée."""

    numero = models.CharField(max_length=20, unique=True)
    annee = models.PositiveSmallIntegerField()
    rang = models.PositiveIntegerField()
    date = models.DateField(null=True, blank=True)
    dossier = models.ForeignKey("discussions.Dossier", null=True, on_delete=models.SET_NULL, related_name="+")
    intitule = models.CharField(max_length=250)
    texte = models.TextField(blank=True)
    lot = models.ForeignKey(Lot, null=True, on_delete=models.SET_NULL, related_name="+")
    publiee_le = models.DateTimeField(auto_now_add=True)

    MENTION = "Reconstituée à partir des archives"

    class Meta:
        ordering = ["-annee", "-rang"]
        unique_together = [("annee", "rang")]

    def __str__(self):
        return f"{self.numero} {self.intitule}"
