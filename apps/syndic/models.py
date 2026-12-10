"""Questions au syndic : panier, validation collective, envois numérotés, suivi des réponses."""
from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone


class Question(models.Model):
    BROUILLON, VALIDATION, VALIDEE, ENVOYEE, REPONDUE, CLOSE = (
        "brouillon", "validation", "validee", "envoyee", "repondue", "close")
    STATUTS = [
        (BROUILLON, "À relire"),
        (VALIDATION, "En cours de validation"),
        (VALIDEE, "Prête à partir"),
        (ENVOYEE, "Envoyée, en attente de réponse"),
        (REPONDUE, "Le syndic a répondu"),
        (CLOSE, "Terminée"),
    ]
    PRIORITES = [("normale", "Normale"), ("urgente", "Urgente")]

    numero = models.CharField(max_length=20, blank=True, db_index=True)
    texte = models.TextField("question")
    contexte = models.TextField("contexte à transmettre", blank=True)
    dossier = models.ForeignKey("discussions.Dossier", on_delete=models.PROTECT, related_name="questions")
    discussion = models.ForeignKey("discussions.Discussion", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="questions_syndic")
    message_source = models.ForeignKey("discussions.Message", null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="+", help_text="Lien interne, jamais transmis au syndic")
    priorite = models.CharField(max_length=10, choices=PRIORITES, default="normale")
    reponse_souhaitee_avant = models.DateField(null=True, blank=True)
    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    cree_le = models.DateTimeField(auto_now_add=True)
    propose_par_assistant = models.BooleanField(default=False)
    statut = models.CharField(max_length=12, choices=STATUTS, default=BROUILLON, db_index=True)
    validee_par = models.CharField(max_length=60, blank=True, help_text="Décision ou validation qui l'autorise")
    regroupee_dans = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL,
                                       related_name="doublons")
    envoyee_le = models.DateTimeField(null=True, blank=True)
    derniere_relance_proposee = models.DateTimeField(null=True, blank=True)
    importee = models.BooleanField(default=False)
    validation = models.ForeignKey("votes.Proposition", null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="questions_validees")

    class Meta:
        ordering = ["-cree_le"]

    def __str__(self):
        return f"{self.numero or 'Brouillon'} {self.texte[:60]}"

    def get_absolute_url(self):
        return reverse("question", args=[self.pk])

    def dernier_echange_cs(self):
        return self.echanges.filter(type__in=[Echange.QUESTION, Echange.RELANCE, Echange.REPONSE_CS]).last()

    def en_retard(self):
        from apps.residence.models import Reglages

        if self.statut != self.ENVOYEE:
            return False
        dernier = self.dernier_echange_cs()
        jours = Reglages.actuels().delai_relance_syndic_jours
        return bool(dernier and (timezone.now() - dernier.le).days >= jours)


class Bordereau(models.Model):
    numero = models.CharField(max_length=20, unique=True)
    questions = models.ManyToManyField(Question, related_name="bordereaux")
    texte = models.TextField(help_text="Exactement ce que le syndic reçoit")
    envoye_le = models.DateTimeField(default=timezone.now)
    envoye_par = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    message_id = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-envoye_le"]

    def __str__(self):
        return self.numero


class Echange(models.Model):
    """Une bulle de la conversation avec le syndic (ou une étape interne, jamais transmise)."""

    QUESTION, REPONSE, RELANCE, REPONSE_CS, INTERNE = "question", "reponse", "relance", "reponse_cs", "interne"
    TYPES = [(QUESTION, "Question"), (REPONSE, "Réponse du syndic"), (RELANCE, "Relance"),
             (REPONSE_CS, "Réponse du CS"), (INTERNE, "Échange interne")]

    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="echanges")
    type = models.CharField(max_length=12, choices=TYPES)
    texte = models.TextField()
    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                               related_name="+")
    expediteur_externe = models.CharField(max_length=200, blank=True)
    le = models.DateTimeField(default=timezone.now)
    pieces = models.JSONField(default=list, blank=True, help_text="Pièces jointes reçues : [{nom, chemin}]")
    message_id = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["le"]

    @property
    def vers_le_syndic(self):
        return self.type in (self.QUESTION, self.RELANCE, self.REPONSE_CS)
