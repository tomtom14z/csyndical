"""Réunions : ordre du jour validé, mode réunion minuté, enregistrement, compte rendu validé."""
from django.conf import settings
from django.db import models
from django.urls import reverse


class Reunion(models.Model):
    PREPARATION, ODJ_VALIDATION, ODJ_VALIDE, EN_COURS, TERMINEE, CR_VALIDATION, CR_VALIDE, CR_ENVOYE = (
        "preparation", "odj_validation", "odj_valide", "en_cours", "terminee", "cr_validation", "cr_valide",
        "cr_envoye")
    STATUTS = [
        (PREPARATION, "Ordre du jour en préparation"),
        (ODJ_VALIDATION, "Ordre du jour en validation"),
        (ODJ_VALIDE, "Ordre du jour validé"),
        (EN_COURS, "Réunion en cours"),
        (TERMINEE, "Compte rendu à préparer"),
        (CR_VALIDATION, "Compte rendu en validation"),
        (CR_VALIDE, "Compte rendu validé"),
        (CR_ENVOYE, "Terminée"),
    ]

    titre = models.CharField(max_length=160, default="Réunion du conseil syndical")
    date = models.DateTimeField()
    lieu = models.CharField(max_length=160, blank=True)
    avec_syndic = models.BooleanField("avec le syndic", default=False)
    statut = models.CharField(max_length=16, choices=STATUTS, default=PREPARATION, db_index=True)
    animateur = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                  related_name="+")
    gardien_temps = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+", verbose_name="gardien du temps")
    secretaire = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+", verbose_name="secrétaire")
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)
    odj_validation = models.ForeignKey("votes.Proposition", null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="+")
    odj_envoye_le = models.DateTimeField(null=True, blank=True)
    debut = models.DateTimeField(null=True, blank=True)
    fin = models.DateTimeField(null=True, blank=True)
    # Enregistrement : seulement si tout le monde est d'accord ; supprimé après validation du compte rendu.
    accord_enregistrement = models.BooleanField(default=False)
    audio = models.FileField(upload_to="reunions/", blank=True)
    transcription = models.TextField(blank=True)
    notes = models.TextField("notes du secrétaire", blank=True)
    cr_texte = models.TextField("compte rendu", blank=True)
    cr_validation = models.ForeignKey("votes.Proposition", null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name="+")
    cr_envoye_le = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date"]

    def __str__(self):
        return f"{self.titre} du {self.date:%d/%m/%Y}"

    def get_absolute_url(self):
        return reverse("reunion", args=[self.pk])

    @property
    def duree_prevue(self):
        return sum(p.duree_min for p in self.points.all())

    @property
    def odj_modifiable(self):
        return self.statut in (self.PREPARATION, self.ODJ_VALIDATION)


class PointODJ(models.Model):
    OBJECTIFS = [("info", "Pour information"), ("discussion", "Pour en parler"), ("decision", "Pour décider")]
    STATUTS = [("a_venir", "À venir"), ("en_cours", "En cours"), ("fait", "Traité"), ("reporte", "Reporté"),
               ("en_ligne", "Suite en ligne")]

    reunion = models.ForeignKey(Reunion, on_delete=models.CASCADE, related_name="points")
    titre = models.CharField(max_length=200)
    porteur = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    duree_min = models.PositiveSmallIntegerField("durée (minutes)", default=10)
    objectif = models.CharField(max_length=10, choices=OBJECTIFS, default="discussion")
    pour_syndic = models.BooleanField("question pour le syndic", default=False)
    question = models.ForeignKey("syndic.Question", null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="+")
    dossier = models.ForeignKey("discussions.Dossier", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    ordre = models.PositiveSmallIntegerField(default=0)
    statut = models.CharField(max_length=10, choices=STATUTS, default="a_venir")
    debut = models.DateTimeField(null=True, blank=True)
    fin = models.DateTimeField(null=True, blank=True)
    prolongations = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "pk"]

    def __str__(self):
        return self.titre

    @property
    def duree_totale_min(self):
        return self.duree_min + 5 * self.prolongations


class Presence(models.Model):
    reunion = models.ForeignKey(Reunion, on_delete=models.CASCADE, related_name="presences")
    membre = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    present = models.BooleanField(default=True)
    accord_enregistrement = models.BooleanField(default=False)

    class Meta:
        unique_together = [("reunion", "membre")]


class Saisie(models.Model):
    """Ce que le secrétaire note pendant la séance."""

    DECISION, ENGAGEMENT, ACTION, PARKING, NOTE = "decision", "engagement", "action", "parking", "note"
    TYPES = [(DECISION, "Décision"), (ENGAGEMENT, "Engagement du syndic"), (ACTION, "Action à faire"),
             (PARKING, "À voir plus tard"), (NOTE, "Note")]

    reunion = models.ForeignKey(Reunion, on_delete=models.CASCADE, related_name="saisies")
    point = models.ForeignKey(PointODJ, null=True, blank=True, on_delete=models.SET_NULL, related_name="saisies")
    type = models.CharField(max_length=10, choices=TYPES)
    texte = models.TextField()
    porteur = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    echeance = models.DateField(null=True, blank=True)
    cree_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)
    traitee = models.BooleanField(default=False, help_text="Déjà transformée en action, question ou sujet")

    class Meta:
        ordering = ["cree_le"]
