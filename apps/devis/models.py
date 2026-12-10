"""Devis, factures, prestataires et bibliothèque de documents."""
from django.conf import settings
from django.db import models
from django.urls import reverse


class Prestataire(models.Model):
    nom = models.CharField(max_length=160)
    siret = models.CharField("SIRET", max_length=20, blank=True)
    metier = models.CharField("métier", max_length=80, blank=True)
    telephone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    adresse = models.CharField(max_length=250, blank=True)
    notes = models.TextField("notes des membres", blank=True)

    class Meta:
        ordering = ["nom"]

    def __str__(self):
        return self.nom

    def get_absolute_url(self):
        return reverse("prestataire", args=[self.pk])


def chemin_devis(instance, filename):
    return f"devis/{filename}"


class Devis(models.Model):
    DEVIS, FACTURE = "devis", "facture"
    TYPES = [(DEVIS, "Devis"), (FACTURE, "Facture")]
    STATUTS = [("recu", "Reçu"), ("retenu", "Retenu"), ("ecarte", "Écarté")]

    type = models.CharField(max_length=10, choices=TYPES, default=DEVIS)
    dossier = models.ForeignKey("discussions.Dossier", on_delete=models.PROTECT, related_name="devis")
    discussion = models.ForeignKey("discussions.Discussion", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="devis")
    prestataire = models.ForeignKey(Prestataire, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="devis")
    fichier = models.FileField(upload_to=chemin_devis, blank=True)
    type_mime = models.CharField(max_length=100, blank=True)
    ajoute_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    ajoute_le = models.DateTimeField(auto_now_add=True)
    statut = models.CharField(max_length=10, choices=STATUTS, default="recu")
    devis_accepte = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="factures", help_text="Pour une facture : le devis accepté")

    # Fiche (pré-remplie par l'assistant, vérifiée par un membre)
    objet = models.CharField(max_length=250, blank=True)
    date_document = models.DateField("date", null=True, blank=True)
    validite = models.CharField("durée de validité", max_length=80, blank=True)
    montant_ht = models.DecimalField("montant HT", max_digits=12, decimal_places=2, null=True, blank=True)
    tva = models.DecimalField("TVA", max_digits=12, decimal_places=2, null=True, blank=True)
    taux_tva = models.CharField("taux de TVA", max_length=40, blank=True)
    montant_ttc = models.DecimalField("montant TTC", max_digits=12, decimal_places=2, null=True, blank=True)
    acompte = models.CharField("acompte demandé", max_length=80, blank=True)
    delai = models.CharField("délai d'exécution", max_length=120, blank=True)
    garanties = models.TextField("garanties et assurances", blank=True)
    conditions_paiement = models.TextField("conditions de paiement", blank=True)
    lignes = models.JSONField(default=list, blank=True)
    analyse = models.JSONField(default=dict, blank=True, help_text="Points relevés par l'assistant")
    verifie_par = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    verifie_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-ajoute_le"]
        verbose_name_plural = "devis"

    def __str__(self):
        return f"{self.get_type_display()} {self.prestataire or ''} {self.objet}".strip()

    def get_absolute_url(self):
        return reverse("devis", args=[self.pk])

    @property
    def est_pdf(self):
        return self.type_mime == "application/pdf" or self.fichier.name.lower().endswith(".pdf")

    def depassements(self):
        """Seuils votés en AG que ce devis dépasse."""
        from apps.residence.models import Reglages

        r, ttc, alertes = Reglages.actuels(), self.montant_ttc or 0, []
        if r.seuil_mise_en_concurrence and ttc >= r.seuil_mise_en_concurrence:
            alertes.append(f"Au-dessus de {r.seuil_mise_en_concurrence} € : la mise en concurrence est obligatoire.")
        elif r.seuil_consultation_cs and ttc >= r.seuil_consultation_cs:
            alertes.append(f"Au-dessus de {r.seuil_consultation_cs} € : le conseil syndical doit être consulté.")
        return alertes


class Document(models.Model):
    """Bibliothèque commune : l'assistant s'appuie dessus pour répondre."""

    CATEGORIES = [
        ("reglement", "Règlement de copropriété"),
        ("pv_ag", "PV d'assemblée générale"),
        ("contrat", "Contrat"),
        ("entretien", "Carnet d'entretien"),
        ("diagnostic", "Diagnostic"),
        ("plan", "Plan"),
        ("devis", "Devis et factures archivés"),
        ("syndic", "Correspondance avec le syndic"),
        ("cs", "Règlement intérieur du CS"),
        ("autre", "Autre"),
    ]
    titre = models.CharField(max_length=200)
    categorie = models.CharField("catégorie", max_length=20, choices=CATEGORIES, default="autre")
    fichier = models.FileField(upload_to="bibliotheque/")
    type_mime = models.CharField(max_length=100, blank=True)
    date_document = models.DateField("date du document", null=True, blank=True)
    valide_jusqua = models.DateField("valable jusqu'au", null=True, blank=True)
    remplace = models.OneToOneField("self", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="nouvelle_version", verbose_name="nouvelle version de")
    texte = models.TextField(blank=True, help_text="Texte extrait, pour la recherche")
    dossier = models.ForeignKey("discussions.Dossier", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="documents")
    ajoute_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    ajoute_le = models.DateTimeField(auto_now_add=True)
    importe = models.BooleanField(default=False)

    class Meta:
        ordering = ["categorie", "-date_document", "titre"]

    def __str__(self):
        return self.titre

    @property
    def est_pdf(self):
        return self.type_mime == "application/pdf" or self.fichier.name.lower().endswith(".pdf")

    @property
    def a_jour(self):
        return not hasattr(self, "nouvelle_version")


def extraire_texte(fichier):
    """Texte d'un PDF (les scans sans texte seront lus par l'assistant)."""
    try:
        from pypdf import PdfReader

        with fichier.open("rb") as f:
            return "\n".join((p.extract_text() or "") for p in PdfReader(f).pages)[:500_000]
    except Exception:
        return ""
