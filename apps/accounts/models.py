"""Membres du conseil syndical et connexion par lien magique."""
import hashlib
import secrets
from datetime import timedelta

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils import timezone


class MembreManager(BaseUserManager):
    def create_user(self, email, prenom="", nom="", **extra):
        if not email:
            raise ValueError("Adresse email obligatoire")
        membre = self.model(email=self.normalize_email(email).lower(), prenom=prenom, nom=nom, **extra)
        membre.set_unusable_password()
        membre.save(using=self._db)
        return membre

    def create_superuser(self, email, prenom="", nom="", password=None, **extra):
        extra.setdefault("est_admin_technique", True)
        extra.setdefault("is_superuser", True)
        return self.create_user(email, prenom, nom, **extra)


class Membre(AbstractBaseUser, PermissionsMixin):
    AFFICHAGES = [("simple", "Affichage simplifié"), ("complet", "Affichage complet")]
    TAILLES = [("normale", "Normale"), ("grande", "Grande")]
    CANAUX = [("email", "Par email"), ("telephone", "Sur mon téléphone"), ("les_deux", "Les deux")]
    FREQUENCES = [
        ("chaque", "À chaque message"),
        ("jour", "Une fois par jour"),
        ("votes", "Seulement pour les votes et les décisions"),
    ]

    email = models.EmailField("adresse email", unique=True)
    prenom = models.CharField("prénom", max_length=60)
    nom = models.CharField("nom", max_length=60, blank=True)
    telephone = models.CharField("téléphone (facultatif)", max_length=20, blank=True)
    is_active = models.BooleanField("compte actif", default=True)
    date_arrivee = models.DateTimeField("arrivée", default=timezone.now)

    # Rôles : ce sont des tâches, pas des pouvoirs de décision.
    est_president = models.BooleanField("président", default=False)
    est_porte_parole = models.BooleanField("porte-parole", default=False)
    porte_parole_depuis = models.DateField("porte-parole depuis", null=True, blank=True)
    est_admin_technique = models.BooleanField("administrateur technique", default=False)

    # Préférences personnelles.
    affichage = models.CharField(max_length=10, choices=AFFICHAGES, default="simple")
    taille_texte = models.CharField("taille du texte", max_length=10, choices=TAILLES, default="grande")
    notif_canal = models.CharField("comment être prévenu", max_length=10, choices=CANAUX, default="email")
    notif_frequence = models.CharField("à quelle fréquence", max_length=10, choices=FREQUENCES, default="chaque")
    premiere_connexion_faite = models.BooleanField(default=False)
    est_assistant = models.BooleanField(default=False, editable=False)
    dernier_resume = models.DateTimeField(null=True, blank=True, editable=False)
    jeton_calendrier = models.CharField(max_length=40, blank=True, editable=False)
    push_secours_averti = models.BooleanField(default=False, editable=False)

    objects = MembreManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["prenom"]

    class Meta:
        ordering = ["prenom", "nom"]
        verbose_name = "membre"

    def __str__(self):
        return self.nom_complet

    @property
    def nom_complet(self):
        return f"{self.prenom} {self.nom}".strip()

    @property
    def initiales(self):
        return (self.prenom[:1] + self.nom[:1]).upper() or "?"

    @property
    def is_staff(self):
        return self.est_admin_technique and self.is_active

    @classmethod
    def assistant(cls):
        """Compte système de l'assistant IA : il écrit dans les discussions, ne se connecte jamais, ne vote pas."""
        m, _ = cls.objects.get_or_create(
            email="assistant@systeme.invalid",
            defaults={"prenom": "Assistant", "is_active": False, "est_assistant": True, "password": "!"},
        )
        return m

    def roles(self):
        r = []
        if self.est_president:
            r.append("Président")
        if self.est_porte_parole:
            r.append("Porte-parole")
        if self.est_admin_technique:
            r.append("Administrateur")
        return r


def _hash(valeur: str) -> str:
    return hashlib.sha256(valeur.encode()).hexdigest()


class JetonConnexion(models.Model):
    """Lien magique + code à 6 chiffres, à usage unique, valable 20 minutes."""

    DUREE = timedelta(minutes=20)
    ESSAIS_MAX = 5

    membre = models.ForeignKey(Membre, on_delete=models.CASCADE, related_name="jetons")
    jeton_hash = models.CharField(max_length=64, unique=True)
    code_hash = models.CharField(max_length=64)
    cree_le = models.DateTimeField(auto_now_add=True)
    expire_le = models.DateTimeField()
    utilise_le = models.DateTimeField(null=True, blank=True)
    essais = models.PositiveSmallIntegerField(default=0)

    @classmethod
    def creer(cls, membre):
        jeton = secrets.token_urlsafe(32)
        code = f"{secrets.randbelow(1_000_000):06d}"
        obj = cls.objects.create(
            membre=membre,
            jeton_hash=_hash(jeton),
            code_hash=_hash(f"{membre.pk}:{code}"),
            expire_le=timezone.now() + cls.DUREE,
        )
        return obj, jeton, code

    @property
    def valide(self):
        return self.utilise_le is None and timezone.now() < self.expire_le and self.essais < self.ESSAIS_MAX

    def consommer(self):
        self.utilise_le = timezone.now()
        self.save(update_fields=["utilise_le"])

    @classmethod
    def depuis_jeton(cls, jeton):
        obj = cls.objects.select_related("membre").filter(jeton_hash=_hash(jeton)).first()
        return obj if obj and obj.valide else None

    @classmethod
    def depuis_code(cls, membre, code):
        obj = cls.objects.filter(membre=membre, utilise_le__isnull=True).order_by("-cree_le").first()
        if not obj or not obj.valide:
            return None
        if obj.code_hash != _hash(f"{membre.pk}:{code.strip()}"):
            obj.essais += 1
            obj.save(update_fields=["essais"])
            return None
        return obj
