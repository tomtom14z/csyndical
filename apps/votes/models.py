"""Propositions, votes et registre des décisions.

Les termes du cahier des charges restent ici ; l'appli affiche des mots simples
(voir templates). Une proposition ne change plus de règles après son ouverture.
"""
import hashlib
import secrets

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone


class Proposition(models.Model):
    CONSENTEMENT = "consentement"
    SIMPLE = "simple"
    OPTIONS = "options"
    SONDAGE = "sondage"
    PROCEDURES = [
        (CONSENTEMENT, "Adoptée si personne ne s'y oppose"),
        (SIMPLE, "Vote pour ou contre"),
        (OPTIONS, "Choisir entre plusieurs possibilités"),
        (SONDAGE, "Simple sondage, sans décision"),
    ]
    OUVERTE = "ouverte"
    ADOPTEE = "adoptee"
    REJETEE = "rejetee"
    SANS_QUORUM = "sans_quorum"
    OBJECTION = "objection"
    REMPLACEE = "remplacee"
    TERMINEE = "terminee"
    STATUTS = [
        (OUVERTE, "En cours"),
        (ADOPTEE, "Adoptée"),
        (REJETEE, "Non adoptée"),
        (SANS_QUORUM, "Pas assez de réponses"),
        (OBJECTION, "Une opposition est maintenue"),
        (REMPLACEE, "Remplacée par une nouvelle version"),
        (TERMINEE, "Sondage terminé"),
    ]

    discussion = models.ForeignKey("discussions.Discussion", on_delete=models.PROTECT, related_name="propositions")
    auteur = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="propositions")
    titre = models.CharField(max_length=160)
    texte = models.TextField()
    procedure = models.CharField(max_length=15, choices=PROCEDURES, default=CONSENTEMENT)
    ouverte_le = models.DateTimeField(default=timezone.now)
    echeance = models.DateTimeField()
    secret = models.BooleanField("vote secret", default=False)
    justification_secret = models.TextField(blank=True)
    resultats_masques = models.BooleanField(default=True)
    urgence = models.BooleanField(default=False)
    justification_urgence = models.TextField(blank=True)
    demandeurs_urgence = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="+")
    version = models.PositiveSmallIntegerField(default=1)
    tour = models.PositiveSmallIntegerField(default=1, help_text="Tour du consentement")
    precedente = models.OneToOneField("self", null=True, blank=True, on_delete=models.PROTECT, related_name="suivante")
    statut = models.CharField(max_length=15, choices=STATUTS, default=OUVERTE, db_index=True)
    cloturee_le = models.DateTimeField(null=True, blank=True)
    nb_membres = models.PositiveSmallIntegerField(default=0, help_text="Membres au moment de la clôture")
    # Ce que la proposition valide (question au syndic, lettre, ordre du jour, compte rendu...)
    objet_type = models.CharField(max_length=30, blank=True)
    objet_id = models.PositiveIntegerField(null=True, blank=True)
    relance_j2 = models.BooleanField(default=False)
    relance_j1 = models.BooleanField(default=False)

    class Meta:
        ordering = ["echeance"]

    def __str__(self):
        return self.titre

    def get_absolute_url(self):
        return reverse("proposition", args=[self.pk])

    @property
    def est_ouverte(self):
        return self.statut == self.OUVERTE

    @property
    def est_decisionnelle(self):
        return self.procedure != self.SONDAGE

    def choix_possibles(self):
        if self.procedure == self.CONSENTEMENT:
            return Vote.CHOIX_CONSENTEMENT
        if self.procedure == self.SIMPLE:
            return Vote.CHOIX_SIMPLE
        return [(str(o.pk), o.libelle) for o in self.options.all()]


class Option(models.Model):
    proposition = models.ForeignKey(Proposition, on_delete=models.CASCADE, related_name="options")
    libelle = models.CharField(max_length=200)
    ordre = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["ordre", "pk"]

    def __str__(self):
        return self.libelle


class Vote(models.Model):
    CHOIX_CONSENTEMENT = [
        ("accord", "D'accord"),
        ("reserve", "J'ai une réserve"),
        ("objection", "Je m'oppose"),
    ]
    CHOIX_SIMPLE = [("pour", "Pour"), ("contre", "Contre"), ("abstention", "Je m'abstiens")]

    proposition = models.ForeignKey(Proposition, on_delete=models.CASCADE, related_name="votes")
    membre = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="votes")
    choix = models.CharField(max_length=20, help_text="Pour un choix entre options : identifiant de l'option préférée")
    second_choix = models.ForeignKey(Option, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    motif = models.TextField(blank=True)
    le = models.DateTimeField(default=timezone.now)
    par_email = models.BooleanField(default=False)

    class Meta:
        unique_together = [("proposition", "membre")]

    def libelle(self):
        return dict(self.proposition.choix_possibles()).get(self.choix, self.choix)


class HistoriqueVote(models.Model):
    """Chaque changement de vote est conservé."""

    vote = models.ForeignKey(Vote, on_delete=models.CASCADE, related_name="historique")
    choix = models.CharField(max_length=20)
    motif = models.TextField(blank=True)
    le = models.DateTimeField()

    class Meta:
        ordering = ["le"]


class JetonVote(models.Model):
    """Lien de vote envoyé par email : sans mot de passe, à usage unique."""

    proposition = models.ForeignKey(Proposition, on_delete=models.CASCADE, related_name="+")
    membre = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    jeton_hash = models.CharField(max_length=64, unique=True)
    utilise_le = models.DateTimeField(null=True, blank=True)

    @staticmethod
    def _hash(j):
        return hashlib.sha256(j.encode()).hexdigest()

    @classmethod
    def creer(cls, proposition, membre):
        jeton = secrets.token_urlsafe(24)
        cls.objects.create(proposition=proposition, membre=membre, jeton_hash=cls._hash(jeton))
        return jeton

    @classmethod
    def trouver(cls, jeton):
        return cls.objects.select_related("proposition", "membre").filter(jeton_hash=cls._hash(jeton)).first()


class Decision(models.Model):
    """Entrée du registre : numérotée, jamais modifiée. On corrige par une nouvelle entrée."""

    numero = models.CharField(max_length=20, unique=True)
    annee = models.PositiveSmallIntegerField()
    rang = models.PositiveIntegerField()
    proposition = models.OneToOneField(Proposition, on_delete=models.PROTECT, related_name="decision")
    date = models.DateTimeField()
    intitule = models.CharField(max_length=160)
    texte = models.TextField()
    procedure = models.CharField(max_length=60)
    resultat = models.CharField(max_length=60)
    adoptee = models.BooleanField()
    decompte = models.JSONField(default=dict)
    detail_nominatif = models.JSONField(default=list, blank=True)
    reserves = models.JSONField(default=list, blank=True)
    corrige = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="corrections")

    class Meta:
        ordering = ["-annee", "-rang"]
        unique_together = [("annee", "rang")]

    def __str__(self):
        return f"{self.numero} {self.intitule}"

    def get_absolute_url(self):
        return reverse("decision", args=[self.numero])

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Une décision du registre ne se modifie pas.")
        super().save(*args, **kwargs)
