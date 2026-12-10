"""Règles de vote du cahier des charges (le silence ne vaut pas accord)."""
from collections import Counter
from datetime import datetime, time, timedelta

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Membre
from apps.residence.emails import programmer
from apps.residence.models import Journal, Reglages

from django.dispatch import Signal

from .models import Decision, HistoriqueVote, JetonVote, Option, Proposition, Vote

DELAI_MINIMUM = timedelta(days=2)

# Envoyé après chaque clôture : les modules (syndic, lettre, réunions) réagissent à l'adoption.
proposition_cloturee = Signal()


class RegleNonRespectee(Exception):
    """Action refusée : le message est affiché tel quel à la personne."""


def membres_actifs():
    return Membre.objects.filter(is_active=True)


def quorum(nb_membres):
    """Majorité des membres : il faut au moins N réponses."""
    return nb_membres // 2 + 1


# --- Ouverture -------------------------------------------------------------

@transaction.atomic
def ouvrir(discussion, auteur, titre, texte, procedure, echeance=None, options=(), secret=False,
           justification_secret="", resultats_masques=True, precedente=None, tour=1, notifier=True,
           objet=None):
    maintenant = timezone.now()
    if echeance is None:
        jour = timezone.localdate() + timedelta(days=Reglages.actuels().delai_vote_jours)
        echeance = timezone.make_aware(datetime.combine(jour, time(20, 0)))
    if echeance - maintenant < DELAI_MINIMUM - timedelta(minutes=5) and not objet:
        raise RegleNonRespectee("Le vote doit durer au moins 2 jours (sauf urgence déclarée par deux membres).")
    if secret and not justification_secret.strip():
        raise RegleNonRespectee("Expliquez pourquoi le vote doit être secret.")
    options = [o.strip() for o in options if o and o.strip()]
    if procedure in (Proposition.OPTIONS, Proposition.SONDAGE) and len(options) < 2:
        raise RegleNonRespectee("Indiquez au moins deux possibilités.")
    prop = Proposition.objects.create(
        discussion=discussion, auteur=auteur, titre=titre, texte=texte, procedure=procedure,
        echeance=echeance, secret=secret, justification_secret=justification_secret,
        resultats_masques=resultats_masques, precedente=precedente,
        version=(precedente.version + 1) if precedente else 1, tour=tour,
        objet_type=objet[0] if objet else (precedente.objet_type if precedente else ""),
        objet_id=objet[1] if objet else (precedente.objet_id if precedente else None),
    )
    for i, libelle in enumerate(options):
        Option.objects.create(proposition=prop, libelle=libelle, ordre=i)
    discussion.derniere_activite = maintenant
    discussion.save(update_fields=["derniere_activite"])
    Journal.noter(auteur, "proposition_ouverte", f"#{prop.pk} {titre}")
    if notifier:
        transaction.on_commit(lambda: notifier_ouverture(prop))
    return prop


def valider_en_72h(discussion, auteur, titre, texte, objet):
    """Validation courte par consentement (72 h par défaut), pour un envoi ou une diffusion."""
    heures = Reglages.actuels().delai_validation_heures
    return ouvrir(discussion, auteur, titre, texte, Proposition.CONSENTEMENT,
                  echeance=timezone.now() + timedelta(hours=heures), objet=objet)


def notifier_ouverture(prop):
    for membre in membres_actifs():
        jeton = JetonVote.creer(prop, membre)
        programmer(membre, f"[{prop.discussion.dossier}] Votre avis est attendu : {prop.titre}", "vote_ouvert",
                   {"proposition_id": prop.pk, "jeton": jeton}, repere=prop.discussion.repere,
                   urgent=prop.urgence)


@transaction.atomic
def amender(prop, auteur, titre, texte):
    """Avant le premier vote on corrige ; après, on crée une nouvelle version et les votes repartent à zéro."""
    if prop.auteur_id != auteur.pk:
        raise RegleNonRespectee("Seule la personne qui a fait la proposition peut la modifier.")
    if prop.statut not in (Proposition.OUVERTE, Proposition.OBJECTION):
        raise RegleNonRespectee("Cette proposition est terminée.")
    if prop.statut == Proposition.OUVERTE and not prop.votes.exists():
        prop.titre, prop.texte = titre, texte
        prop.save(update_fields=["titre", "texte"])
        return prop
    ancienne_options = [o.libelle for o in prop.options.all()]
    prop.statut = Proposition.REMPLACEE
    prop.cloturee_le = timezone.now()
    prop.save(update_fields=["statut", "cloturee_le"])
    tour = prop.tour + 1 if prop.procedure == Proposition.CONSENTEMENT else prop.tour
    r = Reglages.actuels()
    if prop.objet_type:  # validation courte d'un envoi : le délai repart, sans s'allonger
        echeance = timezone.now() + timedelta(hours=r.delai_validation_heures)
    else:
        echeance = max(prop.echeance, timezone.now() + timedelta(days=r.delai_vote_jours))
    return ouvrir(prop.discussion, auteur, titre, texte, prop.procedure, echeance=echeance,
                  options=ancienne_options, secret=prop.secret, justification_secret=prop.justification_secret,
                  resultats_masques=prop.resultats_masques, precedente=prop, tour=tour,
                  objet=(prop.objet_type, prop.objet_id) if prop.objet_type else None)


@transaction.atomic
def declarer_urgence(prop, membre, justification=""):
    """L'urgence se déclare à deux au moins, jamais par une seule personne. Délai ramené à 48 h."""
    if not prop.est_ouverte:
        raise RegleNonRespectee("Cette proposition est terminée.")
    if justification.strip():
        prop.justification_urgence = (prop.justification_urgence + "\n" if prop.justification_urgence else "") + \
            f"{membre.prenom} : {justification.strip()}"
        prop.save(update_fields=["justification_urgence"])
    prop.demandeurs_urgence.add(membre)
    if not prop.urgence and prop.demandeurs_urgence.count() >= 2:
        if not prop.justification_urgence.strip():
            raise RegleNonRespectee("Expliquez pourquoi c'est urgent.")
        prop.urgence = True
        delai = timedelta(hours=Reglages.actuels().delai_urgence_heures)
        prop.echeance = min(prop.echeance, max(prop.ouverte_le + delai, timezone.now() + timedelta(hours=2)))
        prop.save(update_fields=["urgence", "echeance"])
        Journal.noter(membre, "urgence_declaree", f"#{prop.pk}")
    return prop


# --- Vote ------------------------------------------------------------------

@transaction.atomic
def voter(prop, membre, choix, motif="", second_choix=None, par_email=False):
    prop = Proposition.objects.select_for_update().get(pk=prop.pk)
    if not prop.est_ouverte or timezone.now() >= prop.echeance:
        raise RegleNonRespectee("Le vote est terminé.")
    if choix not in dict(prop.choix_possibles()):
        raise RegleNonRespectee("Choisissez une réponse.")
    if prop.procedure == Proposition.CONSENTEMENT and choix in ("objection", "reserve") and not motif.strip():
        raise RegleNonRespectee(
            "Expliquez votre opposition : sans explication, elle n'est pas prise en compte."
            if choix == "objection" else "Expliquez votre réserve en quelques mots."
        )
    second = None
    if second_choix and prop.procedure == Proposition.OPTIONS:
        second = prop.options.filter(pk=second_choix).exclude(pk=choix).first()
    vote = Vote.objects.filter(proposition=prop, membre=membre).first()
    if vote:
        HistoriqueVote.objects.create(vote=vote, choix=vote.choix, motif=vote.motif, le=vote.le)
        vote.choix, vote.motif, vote.second_choix, vote.le, vote.par_email = choix, motif, second, timezone.now(), par_email
        vote.save()
    else:
        vote = Vote.objects.create(proposition=prop, membre=membre, choix=choix, motif=motif,
                                   second_choix=second, par_email=par_email)
    return vote


def deja_repondu(prop):
    return prop.votes.count()


# --- Clôture ---------------------------------------------------------------

def depouiller(prop):
    """Calcule le résultat sans rien enregistrer. Renvoie (statut, décompte, libellé du résultat)."""
    votes = list(prop.votes.all())
    nb_membres = membres_actifs().count()
    a_quorum = len(votes) >= quorum(nb_membres)
    compte = Counter(v.choix for v in votes)
    libelles = dict(prop.choix_possibles())
    decompte = {libelles.get(k, k): compte.get(k, 0) for k in libelles}

    if prop.procedure == Proposition.SONDAGE:
        return Proposition.TERMINEE, decompte, "Sondage terminé"
    if not a_quorum:
        return Proposition.SANS_QUORUM, decompte, "Pas assez de réponses"
    if prop.procedure == Proposition.CONSENTEMENT:
        if compte.get("objection"):
            return Proposition.OBJECTION, decompte, "Une opposition est maintenue"
        return Proposition.ADOPTEE, decompte, "Adoptée, personne ne s'y oppose"
    if prop.procedure == Proposition.SIMPLE:
        if compte.get("pour", 0) > compte.get("contre", 0):
            return Proposition.ADOPTEE, decompte, "Adoptée à la majorité"
        return Proposition.REJETEE, decompte, "Non adoptée"
    # Choix entre options : 2 points pour le premier choix, 1 pour le second.
    points = Counter()
    for v in votes:
        points[v.choix] += 2
        if v.second_choix_id:
            points[str(v.second_choix_id)] += 1
    decompte = {libelles[k]: points.get(k, 0) for k in libelles}
    meilleurs = sorted(points.items(), key=lambda kv: -kv[1])
    if not meilleurs or (len(meilleurs) > 1 and meilleurs[0][1] == meilleurs[1][1]):
        return Proposition.REJETEE, decompte, "Égalité : aucune possibilité ne l'emporte"
    return Proposition.ADOPTEE, decompte, f"Choix retenu : {libelles[meilleurs[0][0]]}"


def _numero_suivant(annee):
    dernier = Decision.objects.select_for_update().filter(annee=annee).order_by("-rang").first()
    rang = (dernier.rang + 1) if dernier else 1
    return rang, f"D-{annee}-{rang:03d}"


@transaction.atomic
def cloturer(prop):
    prop = Proposition.objects.select_for_update().get(pk=prop.pk)
    if not prop.est_ouverte:
        return prop
    statut, decompte, resultat = depouiller(prop)
    prop.statut = statut
    prop.cloturee_le = timezone.now()
    prop.nb_membres = membres_actifs().count()
    prop.save(update_fields=["statut", "cloturee_le", "nb_membres"])

    if prop.est_decisionnelle:
        votes = prop.votes.select_related("membre")
        annee = prop.cloturee_le.year
        rang, numero = _numero_suivant(annee)
        Decision.objects.create(
            numero=numero, annee=annee, rang=rang, proposition=prop, date=prop.cloturee_le,
            intitule=prop.titre, texte=prop.texte, procedure=prop.get_procedure_display(),
            resultat=resultat, adoptee=statut == Proposition.ADOPTEE, decompte=decompte,
            detail_nominatif=[] if prop.secret else [
                {"membre": v.membre.nom_complet, "reponse": v.libelle()} for v in votes],
            reserves=[{"membre": "" if prop.secret else v.membre.nom_complet, "type": v.libelle(), "motif": v.motif}
                      for v in votes if v.motif],
        )
    Journal.noter(None, "proposition_cloturee", f"#{prop.pk} {resultat}")

    # Une opposition maintenue après deux tours passe en vote pour ou contre.
    if statut == Proposition.OBJECTION and prop.tour >= 2:
        ouvrir(prop.discussion, prop.auteur, prop.titre, prop.texte, Proposition.SIMPLE,
               echeance=timezone.now() + timedelta(days=Reglages.actuels().delai_vote_jours),
               precedente=prop, secret=prop.secret, justification_secret=prop.justification_secret)

    if prop.objet_type:
        proposition_cloturee.send(sender=Proposition, proposition=prop)
    transaction.on_commit(lambda: notifier_resultat(prop, resultat))
    return prop


def notifier_resultat(prop, resultat):
    for membre in membres_actifs():
        programmer(membre, f"[{prop.discussion.dossier}] Résultat : {prop.titre}", "vote_resultat",
                   {"proposition_id": prop.pk, "resultat": resultat}, repere=prop.discussion.repere)


# --- Tâches périodiques ----------------------------------------------------

def cloturer_echeances():
    for prop in Proposition.objects.filter(statut=Proposition.OUVERTE, echeance__lte=timezone.now()):
        cloturer(prop)


def relancer():
    """Relance ceux qui n'ont pas répondu, deux jours puis un jour avant l'échéance."""
    maintenant = timezone.now()
    for prop in Proposition.objects.filter(statut=Proposition.OUVERTE, echeance__gt=maintenant):
        reste = prop.echeance - maintenant
        champ = None
        if reste <= timedelta(days=1) and not prop.relance_j1:
            champ = "relance_j1"
        elif reste <= timedelta(days=2) and not prop.relance_j2 and not prop.relance_j1:
            champ = "relance_j2"
        if not champ:
            continue
        setattr(prop, champ, True)
        prop.save(update_fields=[champ])
        ont_vote = prop.votes.values_list("membre_id", flat=True)
        for membre in membres_actifs().exclude(pk__in=ont_vote):
            jeton = JetonVote.creer(prop, membre)
            programmer(membre, f"[{prop.discussion.dossier}] Rappel : votre avis est attendu", "vote_relance",
                       {"proposition_id": prop.pk, "jeton": jeton}, repere=prop.discussion.repere,
                       urgent=prop.urgence)
