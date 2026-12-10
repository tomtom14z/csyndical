"""Relève de la boîte du CS et rattachement des mails reçus."""
import imaplib
import logging
import re

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Membre
from apps.discussions.models import Discussion, Dossier, Message, PieceJointe
from apps.residence.models import Reglages

from . import analyse
from .models import JetonReponse, MailRecu, MailSortant

log = logging.getLogger(__name__)


def adresse_reponse(membre, discussion):
    """cs+r<jeton>@domaine : la réponse retrouve son fil même si l'objet change."""
    interne = Reglages.actuels().email_interne
    if not interne:
        return None
    local, domaine = interne.split("@", 1)
    return f"{local}+r{JetonReponse.pour(membre, discussion).jeton}@{domaine}"


def relever():
    """Tâche périodique : lit les nouveaux mails de la boîte (IMAP)."""
    if not settings.IMAP_HOST:
        return 0
    n = 0
    with imaplib.IMAP4_SSL(settings.IMAP_HOST, settings.IMAP_PORT) as boite:
        boite.login(settings.IMAP_USER, settings.IMAP_PASSWORD)
        boite.select(settings.IMAP_DOSSIER)
        _, ids = boite.search(None, "UNSEEN")
        for num in ids[0].split():
            _, data = boite.fetch(num, "(RFC822)")
            try:
                traiter(data[0][1])
                n += 1
            except Exception:
                log.exception("Mail %s non traité", num)
            boite.store(num, "+FLAGS", "\\Seen")
    return n


def _enregistrer_pieces(msg, message=None):
    pieces = []
    for nom, type_mime, donnees in analyse.pieces_jointes(msg):
        if len(donnees) > settings.TAILLE_MAX_PIECE_JOINTE:
            continue
        if message:
            pj = PieceJointe(message=message, nom=nom[:200], type_mime=type_mime, taille=len(donnees))
            pj.fichier.save(nom, ContentFile(donnees), save=True)
        else:
            chemin = default_storage.save(f"syndic/{timezone.now():%Y/%m}/{nom}", ContentFile(donnees))
            pieces.append({"nom": nom, "chemin": chemin})
    return pieces


@transaction.atomic
def traiter(octets):
    msg = analyse.lire(octets)
    message_id = str(msg.get("Message-ID", "")).strip() or f"<sans-id-{timezone.now().timestamp()}>"
    if MailRecu.objects.filter(message_id=message_id).exists():
        return None
    if msg.get("Auto-Submitted", "no").lower() != "no" or msg.get("X-Autoreply"):
        return MailRecu.objects.create(message_id=message_id, expediteur=str(msg.get("From", ""))[:250],
                                       sujet=str(msg.get("Subject", ""))[:400], statut=MailRecu.IGNORE,
                                       motif="Réponse automatique")
    r = Reglages.actuels()
    de = analyse.adresse(msg.get("From"))
    vers = analyse.adresses(msg, "To", "Cc", "Delivered-To", "X-Original-To")
    sujet = str(msg.get("Subject", ""))
    texte = analyse.texte_brut(msg)
    propre = analyse.nettoyer(texte)
    recu = MailRecu(message_id=message_id, expediteur=de, destinataires=", ".join(vers), sujet=sujet[:400],
                    texte=texte[:100_000], texte_nettoye=propre[:50_000])

    publique = (r.email_public or "").lower()
    if publique and publique in vers:
        return _depuis_le_syndic(recu, msg, sujet + "\n" + texte)
    return _depuis_un_membre(recu, msg, de, vers, sujet, propre)


def _depuis_le_syndic(recu, msg, recherche):
    from apps.syndic.models import Echange, Question
    from apps.syndic.services import enregistrer_reponse_syndic

    numeros = set(analyse.QUESTION_RE.findall(recherche))
    questions = list(Question.objects.filter(numero__in=numeros))
    if not questions:
        en_reponse = str(msg.get("In-Reply-To", "")).strip()
        questions = list(Question.objects.filter(echanges__message_id=en_reponse).distinct()) if en_reponse else []
        if not questions:
            from apps.syndic.models import Bordereau
            b = Bordereau.objects.filter(message_id=en_reponse).first() if en_reponse else None
            questions = list(b.questions.all()) if b else []
    if not questions:
        recu.statut, recu.motif = MailRecu.QUARANTAINE, "Mail reçu sur l'adresse publique, sans numéro de question"
        recu.pieces = _enregistrer_pieces(msg)
        recu.save()
        return recu
    pieces = _enregistrer_pieces(msg)
    enregistrer_reponse_syndic(questions, recu.texte_nettoye or recu.texte, recu.expediteur, pieces, recu.message_id)
    recu.resultat = "Réponse rattachée à " + ", ".join(q.numero for q in questions)
    recu.save()
    return recu


def _discussion_cible(msg, vers, sujet):
    for a in vers:
        m = re.match(r"^[^+@]+\+r([0-9a-f]+)@", a)
        if m:
            j = JetonReponse.objects.select_related("membre", "discussion").filter(jeton=m.group(1)).first()
            if j:
                return j.discussion, j.membre
    for ref in str(msg.get("In-Reply-To", "")).split() + str(msg.get("References", "")).split():
        s = MailSortant.objects.select_related("discussion").filter(message_id=ref.strip()).first()
        if s and s.discussion:
            return s.discussion, None
    m = analyse.REPERE_RE.search(sujet)
    if m:
        return Discussion.objects.filter(pk=m.group(1)).first(), None
    return None, None


def _depuis_un_membre(recu, msg, de, vers, sujet, propre):
    from apps.residence.emails import programmer_externe

    membre = Membre.objects.filter(email__iexact=de, is_active=True).first()
    discussion, membre_attendu = _discussion_cible(msg, vers, sujet)
    if membre is None or (membre_attendu and membre_attendu != membre):
        recu.statut, recu.motif = MailRecu.QUARANTAINE, "Expéditeur inconnu"
        recu.save()
        if de and "noreply" not in de and "no-reply" not in de:
            programmer_externe([de], "Votre message n'a pas été publié",
                               "Bonjour,\n\nVotre message n'a pas été publié : cette adresse n'est pas celle d'un "
                               "membre du conseil syndical. Un membre le lira et le traitera.\n")
        return recu
    if not propre:
        propre = "(pièce jointe)"
    if discussion is None:
        dossier, _ = Dossier.objects.get_or_create(titre="À trier")
        titre = re.sub(r"^\s*((re|tr|fwd?)\s*:\s*)+", "", sujet, flags=re.I).strip() or "Message reçu par mail"
        discussion = Discussion.objects.create(titre=titre[:160], dossier=dossier, auteur=membre)
        recu.resultat = f"Nouvelle discussion {discussion.repere}"
    else:
        recu.resultat = f"Ajouté à {discussion.repere}"
    m = Message.objects.create(discussion=discussion, auteur=membre, texte=propre, par_email=True)
    _enregistrer_pieces(msg, m)
    discussion.derniere_activite = m.cree_le
    discussion.save(update_fields=["derniere_activite"])
    recu.save()
    from apps.discussions.notifications import notifier_message
    transaction.on_commit(lambda: notifier_message(m))
    # Un mail ne vaut jamais vote : on renvoie les boutons pour confirmer.
    if analyse.ressemble_a_un_avis(propre):
        from apps.residence.emails import programmer
        from apps.votes.models import JetonVote, Proposition
        for p in Proposition.objects.filter(discussion=discussion, statut=Proposition.OUVERTE):
            programmer(membre, f"Pour voter : {p.titre}", "vote_ouvert",
                       {"proposition_id": p.pk, "jeton": JetonVote.creer(p, membre)})
    return recu
