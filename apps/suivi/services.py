"""Suivi : phases des dossiers, sujets à trier, actions, échéancier et rappels."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.db.models.signals import post_save
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from apps.discussions.models import Dossier
from apps.residence.emails import programmer
from apps.residence.models import Journal, Reglages
from apps.votes.models import Decision, Proposition
from apps.votes.services import RegleNonRespectee

from .models import MODELES, Action, Attendu, Sujet


# --- Phases --------------------------------------------------------------------

def appliquer_modele(dossier, modele=None):
    """Copie les phases et attendus du modèle dans le dossier (ils restent modifiables)."""
    modele = modele or dossier.modele
    etapes = MODELES.get(modele, MODELES["autre"])
    dossier.modele = modele
    dossier.phases = [{"nom": e["nom"], "decision": bool(e.get("decision"))} for e in etapes]
    dossier.phase = 0
    dossier.save(update_fields=["modele", "phases", "phase"])
    dossier.attendus.filter(fait_le__isnull=True).delete()
    for i, e in enumerate(etapes):
        for texte in e["attendus"]:
            Attendu.objects.create(dossier=dossier, phase=i, texte=texte)


def _nouveau_dossier(sender, instance, created, raw=False, **kw):
    if created and not raw and not instance.phases:
        appliquer_modele(instance)


post_save.connect(_nouveau_dossier, sender=Dossier, dispatch_uid="suivi_nouveau_dossier")


def decision_du_dossier(dossier):
    return Decision.objects.filter(proposition__discussion__dossier=dossier, adoptee=True).order_by("-date").first()


def attendus_restants(dossier):
    return list(dossier.attendus.filter(phase=dossier.phase, fait_le__isnull=True))


def phase_suivante(dossier, membre):
    if dossier.phase + 1 >= len(dossier.phases):
        raise RegleNonRespectee("Ce dossier est déjà à la dernière étape.")
    suivante = dossier.phases[dossier.phase + 1]
    if suivante.get("decision") and not decision_du_dossier(dossier):
        raise RegleNonRespectee("Pour passer à « Décidé », il faut une décision adoptée par un vote dans ce dossier.")
    dossier.phase += 1
    dossier.save(update_fields=["phase"])
    Journal.noter(membre, "phase_dossier", f"{dossier} : {dossier.nom_phase}")


def phase_precedente(dossier, membre):
    if dossier.phase > 0:
        dossier.phase -= 1
        dossier.save(update_fields=["phase"])
        Journal.noter(membre, "phase_dossier", f"{dossier} : retour à {dossier.nom_phase}")


def cocher(attendu, membre, fait=True):
    attendu.fait_le = timezone.now() if fait else None
    attendu.fait_par = membre if fait else None
    attendu.save(update_fields=["fait_le", "fait_par"])


# --- Sujets à trier -----------------------------------------------------------------

def ranger(sujet, dossier, membre):
    sujet.dossier, sujet.statut = dossier, "rattache"
    sujet.save(update_fields=["dossier", "statut"])
    Journal.noter(membre, "sujet_range", f"{sujet} → {dossier}")


def classer(sujet, membre, motif):
    if not motif.strip():
        raise RegleNonRespectee("Dites en quelques mots pourquoi ce sujet est classé.")
    sujet.statut, sujet.motif = "classe", motif.strip()
    sujet.save(update_fields=["statut", "motif"])
    Journal.noter(membre, "sujet_classe", f"{sujet} : {motif}")


def nouveau_dossier_depuis(sujet, membre, modele="autre"):
    d = Dossier.objects.create(titre=sujet.titre[:120], modele=modele, description=sujet.description)
    ranger(sujet, d, membre)
    return d


# --- Échéancier -------------------------------------------------------------------------

@dataclass
class Echeance:
    jour: date
    libelle: str
    url: str
    genre: str
    porteur_id: int | None = None
    heure: time | None = None


def echeancier(membre=None, depuis=None, jours=120):
    """Toutes les dates à venir, triées. `membre` : seulement ce qui le concerne en propre (+ dates communes)."""
    depuis = depuis or timezone.localdate()
    jusqua = depuis + timedelta(days=jours)
    r = Reglages.actuels()
    items = []
    for a in Attendu.objects.filter(fait_le__isnull=True, echeance__range=(depuis, jusqua)).select_related("dossier"):
        items.append(Echeance(a.echeance, f"{a.texte} ({a.dossier})", a.dossier.get_absolute_url(), "attendu",
                              a.porteur_id))
    for a in Action.objects.filter(faite_le__isnull=True, echeance__range=(depuis - timedelta(days=60), jusqua)):
        items.append(Echeance(a.echeance, a.titre, reverse("actions"), "action", a.porteur_id))
    for d in Dossier.objects.filter(archive=False, echeance__range=(depuis, jusqua)):
        items.append(Echeance(d.echeance, f"Dossier : {d.titre}", d.get_absolute_url(), "dossier", d.porteur_id))
    for p in Proposition.objects.filter(statut=Proposition.OUVERTE).exclude(echeance__isnull=True):
        loc = timezone.localtime(p.echeance)
        items.append(Echeance(loc.date(), f"Fin du vote : {p.titre}", reverse("proposition", args=[p.pk]), "vote",
                              heure=loc.time()))
    from apps.reunions.models import Reunion
    for re_ in Reunion.objects.filter(date__date__range=(depuis, jusqua)).exclude(statut=Reunion.CR_ENVOYE):
        loc = timezone.localtime(re_.date)
        items.append(Echeance(loc.date(), re_.titre, re_.get_absolute_url(), "reunion", heure=loc.time()))
    from apps.syndic.models import Question
    for q in Question.objects.filter(statut=Question.ENVOYEE, reponse_souhaitee_avant__range=(depuis, jusqua)):
        items.append(Echeance(q.reponse_souhaitee_avant, f"Réponse attendue du syndic : {q.numero}",
                              q.get_absolute_url(), "syndic"))
    from apps.contrats.models import Contrat
    for c in Contrat.objects.filter(actif=True):
        if depuis <= c.limite_resiliation <= jusqua:
            items.append(Echeance(c.limite_resiliation, f"Dernier jour pour changer le contrat : {c}",
                                  c.get_absolute_url(), "contrat"))
    if r.date_limite_ag and depuis <= r.date_limite_ag <= jusqua:
        items.append(Echeance(r.date_limite_ag, "Dernier jour pour inscrire une question à l'AG", reverse("dossiers_ag"),
                              "ag"))
    if r.date_ag and depuis <= r.date_ag <= jusqua:
        items.append(Echeance(r.date_ag, "Assemblée générale", reverse("dossiers_ag"), "ag"))
    if membre is not None:
        items = [e for e in items if e.porteur_id in (None, membre.pk)]
    return sorted(items, key=lambda e: (e.jour, e.heure or time(0)))


def _ics_echappe(texte):
    return texte.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def calendrier_ics(membre, base_url):
    r = Reglages.actuels()
    lignes = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//CS//Calendrier//FR", "CALSCALE:GREGORIAN",
              f"X-WR-CALNAME:{_ics_echappe(r.nom_affiche)}"]
    maintenant = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    for i, e in enumerate(echeancier(membre, depuis=timezone.localdate() - timedelta(days=30), jours=365)):
        lignes += ["BEGIN:VEVENT", f"UID:{e.genre}-{e.jour:%Y%m%d}-{i}@cs", f"DTSTAMP:{maintenant}"]
        if e.heure:
            debut = timezone.make_aware(datetime.combine(e.jour, e.heure)).astimezone(timezone.utc)
            lignes += [f"DTSTART:{debut:%Y%m%dT%H%M%SZ}", f"DTEND:{debut + timedelta(hours=1):%Y%m%dT%H%M%SZ}"]
        else:
            lignes += [f"DTSTART;VALUE=DATE:{e.jour:%Y%m%d}",
                       f"DTEND;VALUE=DATE:{e.jour + timedelta(days=1):%Y%m%d}"]
        lignes += [f"SUMMARY:{_ics_echappe(e.libelle)}", f"URL:{base_url}{e.url}", "END:VEVENT"]
    lignes.append("END:VCALENDAR")
    return "\r\n".join(lignes) + "\r\n"


# --- Rappels -----------------------------------------------------------------------------------------

def rappels_echeances():
    """Tâche quotidienne : prévient le porteur 7 jours puis 1 jour avant l'échéance d'une action."""
    aujourd_hui = timezone.localdate()
    for champ, jours in (("rappel_7j", 7), ("rappel_1j", 1)):
        qs = Action.objects.filter(faite_le__isnull=True, porteur__isnull=False, porteur__is_active=True,
                                   echeance__lte=aujourd_hui + timedelta(days=jours), **{champ: False})
        for a in qs:
            if jours == 7 and a.echeance <= aujourd_hui + timedelta(days=1):
                setattr(a, champ, True)  # trop tard pour le rappel à 7 jours : on garde celui de la veille
            else:
                programmer(a.porteur, f"À faire avant le {a.echeance:%d/%m} : {a.titre}", "rappel_action",
                           {"action": a.titre, "echeance": date_format(a.echeance, "l j F"), "url": reverse("actions")})
                setattr(a, champ, True)
            a.save(update_fields=[champ])
