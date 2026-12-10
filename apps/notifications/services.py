"""Envoi des notifications sur l'appareil, heures calmes, et email de secours."""
import base64
import json
import logging
from datetime import datetime, timedelta

from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django_q.tasks import async_task

from apps.residence.models import Journal, Reglages

from .models import Abonnement, Notification

log = logging.getLogger(__name__)

# Ce qui compte vraiment : en « les deux », l'email ne part que si la notification n'a pas été ouverte à temps.
IMPORTANTS = {"vote_ouvert", "vote_relance", "vote_resultat", "reponse_syndic", "rappel_action", "reunion_info",
              "lettre_a_relire", "relances_a_faire"}
DELAI_RATTRAPAGE = timedelta(hours=2)


def push_disponible():
    return bool(settings.VAPID_PUBLIC_KEY and settings.VAPID_PRIVATE_KEY)


def _url(contexte):
    if contexte.get("url"):
        return contexte["url"]
    if contexte.get("proposition_id"):
        return reverse("proposition", args=[contexte["proposition_id"]])
    if contexte.get("message_id"):
        from apps.discussions.models import Message
        m = Message.objects.filter(pk=contexte["message_id"]).first()
        if m:
            return f"{m.discussion.get_absolute_url()}#m{m.pk}"
    return "/"


def apres_heures_calmes(moment=None):
    """Renvoie le moment d'envoi : tout de suite, ou la fin des heures calmes."""
    r = Reglages.actuels()
    moment = timezone.localtime(moment or timezone.now())
    debut, fin, h = r.heures_calmes_debut, r.heures_calmes_fin, moment.time()
    calme = (debut <= h or h < fin) if debut > fin else (debut <= h < fin)
    if not calme or debut == fin:
        return moment
    jour = moment.date() if h < fin else moment.date() + timedelta(days=1)
    return timezone.make_aware(datetime.combine(jour, fin))


def prevenir(membre, sujet, gabarit, contexte, repere=None, urgent=False):
    """Notification sur l'appareil. Renvoie False si l'email doit partir tout de suite à la place."""
    if not push_disponible() or not membre.abonnements_push.filter(actif=True).exists():
        avertir_secours(membre)
        return False
    important = gabarit in IMPORTANTS or contexte.get("mention")
    prevue = timezone.now() if urgent else apres_heures_calmes()
    n = Notification(membre=membre, titre=sujet[:200], url=_url(contexte)[:300], prevue_pour=prevue)
    if membre.notif_canal == "les_deux" and important:
        n.email_gabarit, n.email_sujet, n.email_contexte = gabarit, sujet[:250], contexte
        n.email_repere, n.email_avant = repere or "", prevue + DELAI_RATTRAPAGE
    n.save()
    if prevue <= timezone.now():
        async_task(envoyer, n.pk)
    return True


def _cle_privee():
    return settings.VAPID_PRIVATE_KEY


def envoyer(notification_id):
    from pywebpush import WebPushException, webpush

    n = Notification.objects.select_related("membre").filter(pk=notification_id, envoyee_le__isnull=True).first()
    if n is None:
        return
    r = Reglages.actuels()
    non_lues = Notification.objects.filter(membre=n.membre, ouverte_le__isnull=True, envoyee_le__isnull=False).count()
    donnees = json.dumps({"titre": r.nom_affiche, "texte": n.titre,
                          "url": reverse("notification_ouverte", args=[n.pk]), "nb": non_lues + 1})
    reussi = False
    for a in n.membre.abonnements_push.filter(actif=True):
        try:
            webpush(a.info(), donnees, vapid_private_key=_cle_privee(),
                    vapid_claims={"sub": f"mailto:{settings.VAPID_CONTACT}"}, ttl=24 * 3600)
            reussi = True
            if a.echecs:
                a.echecs = 0
                a.save(update_fields=["echecs"])
        except WebPushException as e:
            statut = getattr(e.response, "status_code", None)
            a.echecs += 1
            if statut in (404, 410) or a.echecs >= 5:
                a.actif = False  # appli désinstallée ou autorisation retirée
            a.save(update_fields=["echecs", "actif"])
            log.warning("Notification non remise (%s) : %s", statut, e)
    n.envoyee_le = timezone.now()
    n.save(update_fields=["envoyee_le"])
    if not reussi:
        # L'email prend le relais tout de suite, et la personne est prévenue une fois.
        _email_de_secours(n)
        avertir_secours(n.membre)


def _email_de_secours(n):
    from apps.residence.emails import envoyer as envoyer_email

    if n.email_gabarit and not n.email_traite:
        n.email_traite = True
        n.save(update_fields=["email_traite"])
        async_task(envoyer_email, n.membre_id, n.email_sujet, n.email_gabarit, n.email_contexte, n.email_repere or None)
    elif not n.email_gabarit:
        async_task(envoyer_email, n.membre_id, n.titre, "notification_secours", {"url": n.url})


def avertir_secours(membre):
    if membre.notif_canal == "email" or membre.push_secours_averti:
        return
    membre.push_secours_averti = True
    membre.save(update_fields=["push_secours_averti"])
    from apps.residence.emails import envoyer as envoyer_email
    async_task(envoyer_email, membre.pk, "Les notifications ne marchent pas sur votre téléphone", "push_en_panne",
               {"url": reverse("reglages")})


def traiter_en_attente():
    """Tâche toutes les 5 minutes : notifications après les heures calmes, emails de rattrapage."""
    maintenant = timezone.now()
    for pk in Notification.objects.filter(envoyee_le__isnull=True, prevue_pour__lte=maintenant).values_list("pk", flat=True):
        envoyer(pk)
    for n in Notification.objects.filter(email_traite=False, email_avant__lte=maintenant).exclude(email_gabarit=""):
        if n.ouverte_le:
            n.email_traite = True
            n.save(update_fields=["email_traite"])
        else:
            _email_de_secours(n)


def abonner(membre, donnees, appareil=""):
    cles = donnees.get("keys") or {}
    if not donnees.get("endpoint", "").startswith("https://") or not cles.get("p256dh") or not cles.get("auth"):
        raise ValueError("Abonnement incomplet")
    a, _ = Abonnement.objects.update_or_create(
        endpoint=donnees["endpoint"],
        defaults={"membre": membre, "p256dh": cles["p256dh"], "auth": cles["auth"], "appareil": appareil[:200],
                  "actif": True, "echecs": 0})
    if membre.push_secours_averti:
        membre.push_secours_averti = False
        membre.save(update_fields=["push_secours_averti"])
    Journal.noter(membre, "notifications_activees", a.appareil)
    return a


def generer_cles():
    """Paire de clés VAPID : (publique pour le navigateur, privée pour le serveur), en base64url."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    cle = ec.generate_private_key(ec.SECP256R1())
    privee = cle.private_numbers().private_value.to_bytes(32, "big")
    publique = cle.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)

    def b64(b):
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    return b64(publique), b64(privee)
