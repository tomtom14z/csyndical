"""Déroulé d'une réunion : ordre du jour validé, séance minutée, compte rendu validé puis envoyé."""
from datetime import timedelta

from django.conf import settings
from django.core.mail import make_msgid
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Membre
from apps.discussions.models import discussion_systeme
from apps.residence.emails import programmer, programmer_externe
from apps.residence.models import Journal, Reglages
from apps.syndic.services import numero_suivant, peut_ecrire_au_syndic
from apps.votes.models import Proposition
from apps.votes.services import RegleNonRespectee, amender, proposition_cloturee, valider_en_72h

from .models import PointODJ, Presence, Reunion, Saisie


def _informer(texte, url, libelle, sauf=None):
    for m in Membre.objects.filter(is_active=True).exclude(pk=getattr(sauf, "pk", None)):
        programmer(m, texte[:120], "reunion_info", {"texte": texte, "url": url, "libelle": libelle})


# --- Ordre du jour --------------------------------------------------------------------

def suggestions(reunion):
    """Ce qui pourrait être mis à l'ordre du jour : réponses du syndic à discuter, questions en retard,
    sujets à trier, dossiers pour l'AG."""
    from apps.discussions.models import Dossier
    from apps.suivi.models import Sujet
    from apps.syndic.models import Question

    deja = set(reunion.points.values_list("titre", flat=True))
    items = []
    for q in Question.objects.filter(statut=Question.REPONDUE).select_related("dossier"):
        items.append({"titre": f"Réponse du syndic {q.numero} : {q.texte[:80]}", "question": q.pk,
                      "dossier": q.dossier_id, "objectif": "discussion"})
    if reunion.avec_syndic:
        for q in Question.objects.filter(statut=Question.ENVOYEE).select_related("dossier"):
            if q.en_retard():
                items.append({"titre": f"{q.numero} sans réponse : {q.texte[:80]}", "question": q.pk,
                              "dossier": q.dossier_id, "objectif": "discussion", "pour_syndic": True})
    for s in Sujet.objects.filter(statut="a_trier")[:10]:
        items.append({"titre": s.titre, "objectif": "discussion"})
    for d in Dossier.objects.filter(archive=False, pour_ag=True):
        items.append({"titre": f"Préparer l'AG : {d.titre}", "dossier": d.pk, "objectif": "decision"})
    return [i for i in items if i["titre"] not in deja]


def ajouter_point(reunion, titre, membre=None, **champs):
    if not reunion.odj_modifiable:
        raise RegleNonRespectee("L'ordre du jour est déjà validé.")
    titre = titre.strip()
    if not titre:
        raise RegleNonRespectee("Écrivez le sujet du point.")
    ordre = (reunion.points.order_by("-ordre").values_list("ordre", flat=True).first() or 0) + 1
    p = PointODJ.objects.create(reunion=reunion, titre=titre[:200], ordre=ordre, porteur=champs.pop("porteur", membre),
                                **champs)
    _odj_change(reunion)
    return p


def deplacer(point, sens):
    points = list(point.reunion.points.all())
    i = points.index(point)
    j = i - 1 if sens == "haut" else i + 1
    if 0 <= j < len(points):
        points[i], points[j] = points[j], points[i]
        for rang, p in enumerate(points, 1):
            if p.ordre != rang:
                p.ordre = rang
                p.save(update_fields=["ordre"])
        _odj_change(point.reunion)


def retirer_point(point):
    if not point.reunion.odj_modifiable:
        raise RegleNonRespectee("L'ordre du jour est déjà validé.")
    reunion = point.reunion
    point.delete()
    _odj_change(reunion)


def texte_odj(reunion, pour_syndic=False):
    """Ordre du jour ; la version du syndic ne contient que les points qui le concernent."""
    lignes = [f"{reunion.titre} — {timezone.localtime(reunion.date):%A %d/%m/%Y à %Hh%M}",
              f"Lieu : {reunion.lieu}" if reunion.lieu else "", ""]
    points = reunion.points.filter(pour_syndic=True) if pour_syndic else reunion.points.all()
    for i, p in enumerate(points, 1):
        lignes.append(f"{i}. {p.titre} ({p.duree_min} min" + ("" if pour_syndic else
                                                                 f", {p.get_objectif_display().lower()}") + ")")
    if not pour_syndic:
        lignes += ["", f"Durée prévue : {reunion.duree_prevue} minutes."]
    return "\n".join(x for x in lignes if x is not None)


def _odj_change(reunion):
    """Si l'ordre du jour change pendant sa validation, la validation repart avec le nouveau texte."""
    prop = reunion.odj_validation
    if reunion.statut == Reunion.ODJ_VALIDATION and prop and prop.est_ouverte:
        reunion.odj_validation = amender(prop, prop.auteur, prop.titre, texte_odj(reunion))
        reunion.save(update_fields=["odj_validation"])


@transaction.atomic
def soumettre_odj(reunion, membre):
    if reunion.statut != Reunion.PREPARATION:
        raise RegleNonRespectee("L'ordre du jour est déjà en validation.")
    if not reunion.points.exists():
        raise RegleNonRespectee("Ajoutez au moins un point à l'ordre du jour.")
    d = discussion_systeme("Réunions : ordres du jour et comptes rendus", auteur=membre)
    reunion.odj_validation = valider_en_72h(d, membre, f"Ordre du jour : {reunion}", texte_odj(reunion),
                                            objet=("odj", reunion.pk))
    reunion.statut = Reunion.ODJ_VALIDATION
    reunion.save(update_fields=["odj_validation", "statut"])


def envoyer_odj(reunion, membre):
    """Le porte-parole envoie l'ordre du jour validé au syndic."""
    if not reunion.avec_syndic:
        raise RegleNonRespectee("Cette réunion se fait sans le syndic.")
    if not peut_ecrire_au_syndic(membre):
        raise RegleNonRespectee("Seul le porte-parole, ou le président à défaut, écrit au syndic.")
    if reunion.statut != Reunion.ODJ_VALIDE:
        raise RegleNonRespectee("L'ordre du jour doit d'abord être validé par les membres.")
    r = Reglages.actuels()
    if not r.email_syndic:
        raise RegleNonRespectee("L'adresse du syndic n'est pas renseignée (Administration > Réglages).")
    if not reunion.points.filter(pour_syndic=True).exists():
        raise RegleNonRespectee("Cochez « Question pour le syndic » sur les points qui le concernent : "
                                "lui seul les recevra.")
    texte = (f"Madame, Monsieur,\n\nVoici l'ordre du jour de notre prochaine réunion.\n\n"
             f"{texte_odj(reunion, pour_syndic=True)}\n\n"
             "Merci de nous confirmer votre présence en répondant à ce message.\n\n"
             f"Cordialement,\nLe conseil syndical\n{r.nom_affiche}")
    sujet = f"[{r.nom_affiche}] Ordre du jour : {reunion}"
    transaction.on_commit(lambda: programmer_externe([r.email_syndic], sujet, texte))
    reunion.odj_envoye_le = timezone.now()
    reunion.save(update_fields=["odj_envoye_le"])
    Journal.noter(membre, "odj_envoye", str(reunion))


def rappel_odj():
    """Tâche quotidienne : rappelle au porte-parole d'envoyer l'ordre du jour au syndic à temps,
    et aux membres de valider un ordre du jour qui tarde."""
    r = Reglages.actuels()
    limite = timezone.now() + timedelta(days=r.delai_odj_syndic_jours + 3)
    for reunion in Reunion.objects.filter(avec_syndic=True, odj_envoye_le__isnull=True, date__gt=timezone.now(),
                                          date__lte=limite):
        if reunion.statut == Reunion.ODJ_VALIDE:
            for m in Membre.objects.filter(is_active=True, est_porte_parole=True) or \
                    Membre.objects.filter(is_active=True, est_president=True):
                programmer(m, f"Ordre du jour à envoyer au syndic : {reunion}", "reunion_info",
                           {"texte": f"l'ordre du jour de la réunion du {timezone.localtime(reunion.date):%d/%m} est "
                                     f"validé. Il doit partir au syndic au moins {r.delai_odj_syndic_jours} jours avant.",
                            "url": reunion.get_absolute_url(), "libelle": "Envoyer l'ordre du jour"})


# --- Séance -------------------------------------------------------------------------------

def demarrer(reunion, membre):
    if reunion.statut not in (Reunion.ODJ_VALIDE, Reunion.PREPARATION, Reunion.ODJ_VALIDATION):
        raise RegleNonRespectee("Cette réunion a déjà eu lieu.")
    reunion.statut, reunion.debut = Reunion.EN_COURS, timezone.now()
    reunion.save(update_fields=["statut", "debut"])
    for m in Membre.objects.filter(is_active=True):
        Presence.objects.get_or_create(reunion=reunion, membre=m, defaults={"present": False})
    point = reunion.points.filter(statut="a_venir").first()
    if point:
        point.statut, point.debut = "en_cours", timezone.now()
        point.save(update_fields=["statut", "debut"])
    Journal.noter(membre, "reunion_demarree", str(reunion))


def bilan_temps(reunion):
    """Temps prévu et temps réel par point, pour mieux calibrer la réunion suivante."""
    lignes = []
    for p in reunion.points.all():
        reel = round((p.fin - p.debut).total_seconds() / 60) if p.debut and p.fin else None
        lignes.append({"point": p, "prevu": p.duree_min, "reel": reel})
    return lignes


def quorum_atteint(reunion):
    from apps.votes.services import membres_actifs, quorum
    return reunion.presences.filter(present=True).count() >= quorum(membres_actifs().count())


def point_en_cours(reunion):
    return reunion.points.filter(statut="en_cours").first()


def _passer(reunion, statut):
    p = point_en_cours(reunion)
    if p:
        p.statut, p.fin = statut, timezone.now()
        p.save(update_fields=["statut", "fin"])
    suivant = reunion.points.filter(statut="a_venir").first()
    if suivant:
        suivant.statut, suivant.debut = "en_cours", timezone.now()
        suivant.save(update_fields=["statut", "debut"])
    return suivant


def point_suivant(reunion):
    return _passer(reunion, "fait")


def prolonger(reunion):
    p = point_en_cours(reunion)
    if p:
        p.prolongations += 1
        p.save(update_fields=["prolongations"])
    return p


def reporter(reunion, membre):
    """Le point en cours est reporté : il devient un sujet à trier pour une prochaine fois."""
    p = point_en_cours(reunion)
    if p:
        _vers_sujet(reunion, membre, f"Reporté : {p.titre}", "parking", p.dossier)
    return _passer(reunion, "reporte")


def poursuivre_en_ligne(reunion, membre):
    """Le point en cours se poursuit dans une discussion de l'appli."""
    from apps.discussions.models import Discussion, Dossier

    p = point_en_cours(reunion)
    if p:
        dossier = p.dossier or Dossier.objects.get_or_create(titre="Conseil syndical")[0]
        Discussion.objects.create(titre=p.titre[:160], dossier=dossier, auteur=membre)
    return _passer(reunion, "en_ligne")


def _vers_sujet(reunion, membre, titre, source, dossier=None):
    from apps.suivi.models import Sujet

    return Sujet.objects.create(titre=titre[:200], description=f"Noté pendant : {reunion}", source=source,
                                cree_par=membre, dossier=dossier, statut="rattache" if dossier else "a_trier")


def saisir(reunion, membre, type_, texte, porteur=None, echeance=None):
    texte = texte.strip()
    if not texte:
        raise RegleNonRespectee("Écrivez ce qu'il faut noter.")
    return Saisie.objects.create(reunion=reunion, point=point_en_cours(reunion), type=type_, texte=texte,
                                 porteur=porteur, echeance=echeance or None, cree_par=membre)


@transaction.atomic
def terminer(reunion, membre):
    """Fin de séance : les actions, les sujets « à voir plus tard » et les engagements du syndic
    sont rangés automatiquement."""
    from apps.suivi.models import Action
    from apps.syndic.models import Echange, Question

    p = point_en_cours(reunion)
    if p:
        p.statut, p.fin = "fait", timezone.now()
        p.save(update_fields=["statut", "fin"])
    for s in reunion.saisies.filter(traitee=False):
        dossier = s.point.dossier if s.point else None
        if s.type == Saisie.ACTION:
            Action.objects.create(titre=s.texte[:250], porteur=s.porteur, echeance=s.echeance, dossier=dossier,
                                  reunion=reunion)
        elif s.type == Saisie.PARKING:
            _vers_sujet(reunion, membre, s.texte, "parking")
        elif s.type == Saisie.ENGAGEMENT and dossier:
            q = Question.objects.create(
                numero=numero_suivant("Q", Question), texte=s.texte, dossier=dossier, auteur=membre,
                statut=Question.ENVOYEE, envoyee_le=timezone.now(), reponse_souhaitee_avant=s.echeance,
                validee_par=f"Engagement pris en réunion le {timezone.localdate():%d/%m/%Y}")
            Echange.objects.create(question=q, type=Echange.QUESTION, auteur=membre,
                                   texte=f"Engagement pris par le syndic en réunion : {s.texte}")
        else:
            continue
        s.traitee = True
        s.save(update_fields=["traitee"])
    reunion.statut, reunion.fin = Reunion.TERMINEE, timezone.now()
    reunion.save(update_fields=["statut", "fin"])
    Journal.noter(membre, "reunion_terminee", str(reunion))


# --- Enregistrement et compte rendu ---------------------------------------------------------

def enregistrement_autorise(reunion):
    """Tous les présents ont dit oui (le syndic donne son accord à l'oral, noté par l'animateur)."""
    presents = reunion.presences.filter(present=True)
    return presents.exists() and not presents.filter(accord_enregistrement=False).exists() and \
        (not reunion.avec_syndic or reunion.accord_enregistrement)


def transcrire(reunion):
    """Transcription de l'enregistrement par le service choisi (réglage TRANSCRIPTION_SERVICE)."""
    service = getattr(settings, "TRANSCRIPTION_SERVICE", "")
    if not reunion.audio:
        raise RegleNonRespectee("Aucun enregistrement à transcrire.")
    if not service:
        raise RegleNonRespectee("Le service de transcription n'est pas encore choisi. En attendant, le compte rendu "
                                "se prépare à partir des notes.")
    from importlib import import_module

    module, fonction = service.rsplit(".", 1)
    with reunion.audio.open("rb") as f:
        reunion.transcription = getattr(import_module(module), fonction)(f, reunion.audio.name)
    reunion.save(update_fields=["transcription"])


def brouillon_sans_assistant(reunion):
    """Compte rendu préparé à partir de l'ordre du jour et des notes, sans l'assistant."""
    lignes = [f"Compte rendu — {reunion}", ""]
    presents = [p.membre.nom_complet for p in reunion.presences.filter(present=True).select_related("membre")]
    if presents:
        lignes.append("Présents : " + ", ".join(presents) + (" ; le syndic." if reunion.avec_syndic else "."))
        lignes.append("")
    for i, p in enumerate(reunion.points.all(), 1):
        lignes.append(f"{i}. {p.titre}" + {"reporte": " (reporté)", "en_ligne": " (suite en ligne)"}.get(p.statut, ""))
        for s in p.saisies.all():
            lignes.append(f"   - {s.get_type_display()} : {s.texte}" +
                          (f" ({s.porteur.prenom}" + (f", avant le {s.echeance:%d/%m}" if s.echeance else "") + ")"
                           if s.porteur else ""))
    autres = reunion.saisies.filter(point__isnull=True)
    if autres:
        lignes += ["", "Autres points notés :"] + [f"   - {s.get_type_display()} : {s.texte}" for s in autres]
    if reunion.notes:
        lignes += ["", "Notes :", reunion.notes]
    return "\n".join(lignes)


def rediger_cr(reunion, membre):
    from apps.assistant.client import AssistantIndisponible, appeler

    base = brouillon_sans_assistant(reunion)
    if not reunion.transcription and not reunion.notes:
        reunion.cr_texte = base
    else:
        try:
            reunion.cr_texte = appeler("compte_rendu", [{"type": "text", "text": (
                "Rédige le compte rendu de cette réunion du conseil syndical. Plan : présents, puis pour chaque point "
                "de l'ordre du jour ce qui a été dit en bref, les décisions, les engagements du syndic, les actions "
                "(qui, pour quand). Phrases courtes, mots simples, ton neutre. Ne rapporte pas les propos personnels "
                "ou vifs. Ne mets pas d'avertissement.\n\n"
                f"Trame et notes :\n{base}\n\nTranscription :\n{reunion.transcription[:150000] or '(aucune)'}")}],
                membre=membre)
        except AssistantIndisponible:
            reunion.cr_texte = base
    reunion.save(update_fields=["cr_texte"])


@transaction.atomic
def soumettre_cr(reunion, membre):
    if reunion.statut not in (Reunion.TERMINEE, Reunion.CR_VALIDATION):
        raise RegleNonRespectee("Le compte rendu n'est pas prêt à être validé.")
    if not reunion.cr_texte.strip():
        raise RegleNonRespectee("Préparez d'abord le texte du compte rendu.")
    prop = reunion.cr_validation
    if reunion.statut == Reunion.CR_VALIDATION and prop and prop.est_ouverte:
        reunion.cr_validation = amender(prop, prop.auteur, prop.titre, reunion.cr_texte)
    else:
        d = discussion_systeme("Réunions : ordres du jour et comptes rendus", auteur=membre)
        reunion.cr_validation = valider_en_72h(d, membre, f"Compte rendu : {reunion}", reunion.cr_texte,
                                               objet=("cr", reunion.pk))
    reunion.statut = Reunion.CR_VALIDATION
    reunion.save(update_fields=["cr_validation", "statut"])


def _supprimer_enregistrement(reunion):
    if reunion.audio:
        reunion.audio.delete(save=False)
    reunion.audio, reunion.transcription = "", ""


def _apres_validation(sender, proposition, **kw):
    if proposition.objet_type not in ("odj", "cr"):
        return
    reunion = Reunion.objects.filter(pk=proposition.objet_id).first()
    if not reunion:
        return
    adoptee = proposition.statut == Proposition.ADOPTEE
    if proposition.objet_type == "odj" and reunion.statut == Reunion.ODJ_VALIDATION:
        reunion.statut = Reunion.ODJ_VALIDE if adoptee else Reunion.PREPARATION
        reunion.save(update_fields=["statut"])
    elif proposition.objet_type == "cr" and reunion.statut == Reunion.CR_VALIDATION:
        if adoptee:
            _supprimer_enregistrement(reunion)
            reunion.statut = Reunion.CR_VALIDE if reunion.avec_syndic else Reunion.CR_ENVOYE
        else:
            reunion.statut = Reunion.TERMINEE
        reunion.save(update_fields=["statut", "audio", "transcription"])


proposition_cloturee.connect(_apres_validation, dispatch_uid="reunions_validation")


def envoyer_cr(reunion, membre):
    if reunion.statut != Reunion.CR_VALIDE:
        raise RegleNonRespectee("Le compte rendu doit d'abord être validé par les membres.")
    if not peut_ecrire_au_syndic(membre):
        raise RegleNonRespectee("Seul le porte-parole, ou le président à défaut, écrit au syndic.")
    r = Reglages.actuels()
    if not r.email_syndic:
        raise RegleNonRespectee("L'adresse du syndic n'est pas renseignée (Administration > Réglages).")
    texte = (f"Madame, Monsieur,\n\nVoici le compte rendu validé de notre réunion.\n\n{reunion.cr_texte}\n\n"
             f"Cordialement,\nLe conseil syndical\n{r.nom_affiche}")
    domaine = (r.email_public or "cs.invalid").split("@")[-1]
    msgid = make_msgid(domain=domaine)
    transaction.on_commit(lambda: programmer_externe([r.email_syndic], f"[{r.nom_affiche}] Compte rendu : {reunion}",
                                                     texte, message_id=msgid))
    reunion.statut, reunion.cr_envoye_le = Reunion.CR_ENVOYE, timezone.now()
    reunion.save(update_fields=["statut", "cr_envoye_le"])
    Journal.noter(membre, "cr_envoye", str(reunion))


def url_reunion(reunion):
    return reverse("reunion", args=[reunion.pk])
