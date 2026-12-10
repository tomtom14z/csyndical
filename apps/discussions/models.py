"""Dossiers, discussions (fils), messages et pièces jointes."""
import re

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

YOUTUBE_RE = re.compile(
    r"(?:https?://)?(?:www\.|m\.)?(?:youtube\.com/(?:watch\?v=|shorts/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})"
)


class Dossier(models.Model):
    MODELES = [
        ("travaux", "Travaux"),
        ("contrat", "Contrat"),
        ("sinistre", "Sinistre"),
        ("question", "Question simple"),
        ("autre", "Autre"),
    ]
    titre = models.CharField(max_length=120)
    modele = models.CharField("type de dossier", max_length=20, choices=MODELES, default="autre")
    description = models.TextField(blank=True)
    cree_le = models.DateTimeField(auto_now_add=True)
    archive = models.BooleanField(default=False)
    # Suivi (lot 4) : phases et attendus copiés du modèle, modifiables
    phases = models.JSONField(default=list, blank=True)
    phase = models.PositiveSmallIntegerField(default=0)
    porteur = models.ForeignKey("accounts.Membre", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    echeance = models.DateField("échéance", null=True, blank=True)
    pour_ag = models.BooleanField("à présenter à l'AG", default=False)

    class Meta:
        ordering = ["titre"]

    def __str__(self):
        return self.titre

    def get_absolute_url(self):
        return reverse("dossier", args=[self.pk])

    @property
    def nom_phase(self):
        return self.phases[self.phase]["nom"] if self.phases and self.phase < len(self.phases) else ""


class Discussion(models.Model):
    STATUTS = [("ouvert", "En cours"), ("attente", "En attente"), ("clos", "Terminée")]

    titre = models.CharField(max_length=160)
    dossier = models.ForeignKey(Dossier, on_delete=models.PROTECT, related_name="discussions")
    statut = models.CharField(max_length=10, choices=STATUTS, default="ouvert")
    etiquettes = models.CharField("étiquettes", max_length=200, blank=True, help_text="Séparées par des virgules")
    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)
    derniere_activite = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-derniere_activite"]

    def __str__(self):
        return self.titre

    def get_absolute_url(self):
        return reverse("discussion", args=[self.pk])

    @property
    def repere(self):
        """Repère court utilisé dans l'objet des mails, par exemple [CS-42]."""
        return f"CS-{self.pk}"

    def liste_etiquettes(self):
        return [e.strip() for e in self.etiquettes.split(",") if e.strip()]

    def non_lus_pour(self, membre):
        lecture = self.lectures.filter(membre=membre).first()
        qs = self.messages.exclude(auteur=membre)
        if lecture:
            qs = qs.filter(cree_le__gt=lecture.lu_jusqua)
        return qs.count()

    def marquer_lu(self, membre):
        Lecture.objects.update_or_create(discussion=self, membre=membre, defaults={"lu_jusqua": timezone.now()})


class Message(models.Model):
    discussion = models.ForeignKey(Discussion, on_delete=models.CASCADE, related_name="messages")
    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="messages")
    texte = models.TextField()
    cite = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    cree_le = models.DateTimeField(default=timezone.now, db_index=True)
    modifie_le = models.DateTimeField(null=True, blank=True)
    retire_le = models.DateTimeField(null=True, blank=True)
    par_email = models.BooleanField(default=False)

    class Meta:
        ordering = ["cree_le"]

    def __str__(self):
        return f"{self.auteur} : {self.texte[:40]}"

    @property
    def retire(self):
        return self.retire_le is not None

    def videos_youtube(self):
        if self.retire:
            return []
        return list(dict.fromkeys(YOUTUBE_RE.findall(self.texte)))

    def modifier(self, nouveau_texte):
        Revision.objects.create(message=self, texte=self.texte)
        self.texte = nouveau_texte
        self.modifie_le = timezone.now()
        self.save(update_fields=["texte", "modifie_le"])

    def retirer(self):
        Revision.objects.create(message=self, texte=self.texte)
        self.retire_le = timezone.now()
        self.save(update_fields=["retire_le"])


class Revision(models.Model):
    """Historique visible des modifications d'un message."""

    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="revisions")
    texte = models.TextField()
    le = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["le"]


def chemin_piece(instance, filename):
    return f"pieces/{timezone.now():%Y/%m}/{filename}"


class PieceJointe(models.Model):
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="pieces")
    fichier = models.FileField(upload_to=chemin_piece)
    nom = models.CharField(max_length=200)
    type_mime = models.CharField(max_length=100, blank=True)
    taille = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.nom

    @property
    def est_image(self):
        return self.type_mime.startswith("image/")

    @property
    def est_pdf(self):
        return self.type_mime == "application/pdf"

    @property
    def taille_lisible(self):
        t = self.taille
        if t < 1024 * 1024:
            return f"{max(1, t // 1024)} Ko"
        return f"{t / (1024 * 1024):.1f} Mo".replace(".", ",")


class Reaction(models.Model):
    """Réaction rapide (vu, merci). Une réaction n'est jamais un vote."""

    TYPES = [("vu", "Vu"), ("merci", "Merci")]
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name="reactions")
    membre = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    type = models.CharField(max_length=10, choices=TYPES)

    class Meta:
        unique_together = [("message", "membre", "type")]


class Lecture(models.Model):
    discussion = models.ForeignKey(Discussion, on_delete=models.CASCADE, related_name="lectures")
    membre = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    lu_jusqua = models.DateTimeField()

    class Meta:
        unique_together = [("discussion", "membre")]


def discussion_systeme(titre, dossier="Conseil syndical", auteur=None):
    """Discussion de service (validations, lettres...), créée au besoin."""
    from apps.accounts.models import Membre

    dossier_obj, _ = Dossier.objects.get_or_create(titre=dossier)
    d = Discussion.objects.filter(titre=titre, dossier=dossier_obj).first()
    return d or Discussion.objects.create(titre=titre, dossier=dossier_obj, auteur=auteur or Membre.assistant())
