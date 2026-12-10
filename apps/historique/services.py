"""Import de l'historique : lecture de l'export .mbox, analyse par l'assistant, validation, publication.

Rien n'est envoyé à personne pendant l'import (ni notification, ni mail au syndic), sauf la demande
d'accord aux membres, groupée pour plusieurs dossiers.
"""
import hashlib
import logging
import mailbox
import mimetypes
import re
from datetime import date, timedelta
from decimal import Decimal
from email.utils import getaddresses, parsedate_to_datetime
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.models import Membre
from apps.discussions.models import Discussion, Dossier, discussion_systeme
from apps.passerelle import analyse
from apps.residence.models import Journal, Reglages
from apps.votes.models import Proposition
from apps.votes.services import RegleNonRespectee, proposition_cloturee, valider_en_72h

from .models import Conversation, DecisionHistorique, Element, Import, Lot, PieceImportee

log = logging.getLogger(__name__)

MODELE_TRI = "claude-haiku-5-5"  # trier des sujets de mails : un petit modèle suffit et coûte peu
TAILLE_MAIL = 4000          # caractères gardés par mail, après nettoyage
TAILLE_LOT = 200_000        # caractères envoyés à l'assistant par dossier
PAR_PAQUET = 60             # conversations par demande de tri
TYPES_PIECES = ("application/pdf", "image/", "application/msword", "application/vnd.openxmlformats",
                "application/vnd.oasis", "application/vnd.ms-excel")
SUJET_RE = re.compile(r"^\s*((re|tr|fw|fwd|réf|ref)\s*:\s*|\[[^\]]*\]\s*)+", re.I)


# --- Lecture de l'export -----------------------------------------------------------

def sujet_normalise(sujet):
    return SUJET_RE.sub("", sujet or "").strip().lower()


def _date(msg):
    try:
        d = parsedate_to_datetime(str(msg.get("Date", "")))
        return d if d.tzinfo else timezone.make_aware(d)
    except (TypeError, ValueError, IndexError):
        return None


def _nom(valeur):
    noms = getaddresses([str(valeur or "")])
    if not noms:
        return "?"
    nom, adr = noms[0]
    return (nom or adr.split("@")[0]).strip() or "?"


def lire_mbox(import_id, chemin, domaine_syndic="", effacer=False):
    """Regroupe les mails en conversations. Garde le texte nettoyé (interne) et les pièces jointes utiles.
    Avec `effacer`, le fichier reçu est supprimé ensuite : les mails bruts ne restent pas sur le serveur."""
    try:
        return _lire_mbox(import_id, chemin, domaine_syndic)
    finally:
        if effacer:
            Path(chemin).unlink(missing_ok=True)


def _lire_mbox(import_id, chemin, domaine_syndic):
    imp = Import.objects.get(pk=import_id)
    domaine_syndic = (domaine_syndic or Reglages.actuels().email_syndic.split("@")[-1]).lower()
    messages = []
    for brut in mailbox.mbox(chemin, factory=None, create=False):
        msg = analyse.lire(brut.as_bytes())
        messages.append((_date(msg) or timezone.now(), msg))
    messages.sort(key=lambda x: x[0])
    par_id, par_sujet, nb = {}, {}, 0
    for quand, msg in messages:
        nb += 1
        mid = str(msg.get("Message-ID", "")).strip()
        refs = re.findall(r"<[^>]+>", f"{msg.get('In-Reply-To', '')} {msg.get('References', '')}")
        conv = next((par_id[r] for r in refs if r in par_id), None)
        cle = sujet_normalise(str(msg.get("Subject", "")))
        if conv is None and cle and cle in par_sujet and quand - par_sujet[cle].fin < timedelta(days=120):
            conv = par_sujet[cle]
        if conv is None:
            conv = Conversation(origine=imp, sujet=str(msg.get("Subject", "") or "(sans objet)")[:250], debut=quand,
                                texte="")
        expediteur = _nom(msg.get("From"))
        adresses = analyse.adresses(msg, "From", "To", "Cc")
        if domaine_syndic and any(a.endswith("@" + domaine_syndic) for a in adresses):
            conv.avec_syndic = True
        texte = analyse.nettoyer(analyse.texte_brut(msg))[:TAILLE_MAIL]
        conv.texte += f"\n[{timezone.localtime(quand):%d/%m/%Y}] {expediteur} : {texte}\n"
        noms = set(filter(None, conv.participants.split(", "))) | {expediteur}
        conv.participants = ", ".join(sorted(noms))[:500]
        conv.fin, conv.nb_mails = quand, conv.nb_mails + 1
        conv.save()
        if mid:
            par_id[mid] = conv
        if cle:
            par_sujet[cle] = conv
        for nom, type_mime, donnees in analyse.pieces_jointes(msg):
            ajouter_piece(imp, nom, type_mime, donnees, quand.date(), conversation=conv)
    imp.nb_mails = nb
    imp.estimation_eur = estimer(imp)
    imp.save(update_fields=["nb_mails", "estimation_eur"])
    return imp


def ajouter_piece(imp, nom, type_mime, donnees, quand=None, conversation=None):
    if not type_mime.startswith(TYPES_PIECES) or not donnees or len(donnees) > settings.TAILLE_MAX_PIECE_JOINTE:
        return None
    empreinte = hashlib.sha256(donnees).hexdigest()
    if PieceImportee.objects.filter(empreinte=empreinte).exists():
        return None  # déjà reçue (même pièce envoyée plusieurs fois)
    p = PieceImportee(origine=imp, nom=nom[:250], type_mime=type_mime, date=quand, empreinte=empreinte,
                      conversation=conversation)
    p.fichier.save(Path(nom).name[:100] or "piece", ContentFile(donnees), save=False)
    p.save()
    return p


def importer_dossier(imp, dossier):
    """Documents d'un dossier de l'ordinateur ou d'une clé USB (PDF, photos, bureautique)."""
    n = 0
    for f in sorted(Path(dossier).rglob("*")):
        if f.is_file() and not f.name.startswith("."):
            type_mime = mimetypes.guess_type(f.name)[0] or ""
            quand = date.fromtimestamp(f.stat().st_mtime)
            if ajouter_piece(imp, f.name, type_mime, f.read_bytes(), quand):
                n += 1
    return n


# --- Coût ------------------------------------------------------------------------------------------

def _prix(modele):
    from apps.assistant.client import PRIX
    return PRIX.get(modele, (5.0, 25.0))


def estimer(imp):
    """Estimation prudente du coût de l'analyse, en euros (1 jeton ≈ 3,5 caractères en français)."""
    convs = imp.conversations.all()
    n = convs.count()
    caracteres = sum(min(len(c.texte), TAILLE_LOT) for c in convs)
    tri_in, tri_out = n * 250, n * 40
    nb_lots = max(1, n // 6)
    synth_in, synth_out = caracteres / 3.5 + nb_lots * 1500, nb_lots * 5000
    from apps.assistant.client import fournisseur

    pt_in, pt_out = _prix(MODELE_TRI)
    ps_in, ps_out = _prix(settings.ASSISTANT_MODELE)
    usd = 0.0  # le modèle local ne coûte rien
    if fournisseur("historique_tri") == "payant":
        usd += (tri_in * pt_in + tri_out * pt_out) / 1_000_000
    if fournisseur("historique_synthese") == "payant":
        usd += (synth_in * ps_in + synth_out * ps_out) / 1_000_000
    return Decimal(str(round(usd * settings.TAUX_USD_EUR * 1.2, 2)))


def depense(imp):
    from apps.assistant.models import RequeteIA
    total = RequeteIA.objects.filter(fonction__startswith="historique", ponctuel=True,
                                     quand__gte=imp.cree_le).aggregate(s=Sum("cout_eur"))["s"]
    return total or Decimal(0)


def _verifier_budget(imp):
    if imp.budget_eur and depense(imp) >= imp.budget_eur:
        from apps.assistant.client import AssistantIndisponible
        raise AssistantIndisponible(f"Le budget prévu pour l'import ({imp.budget_eur} €) est atteint.")


# --- Analyse par l'assistant ------------------------------------------------------------------

SCHEMA_TRI = {
    "type": "object", "additionalProperties": False, "required": ["conversations"],
    "properties": {"conversations": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["id", "hors_sujet", "dossier"],
        "properties": {"id": {"type": "integer"}, "hors_sujet": {"type": "boolean"},
                       "dossier": {"type": "string", "description": "Nom court du dossier, vide si hors sujet"}}}}},
}

SCHEMA_SYNTHESE = {
    "type": "object", "additionalProperties": False,
    "required": ["synthese", "decisions", "questions_syndic", "sujets_en_suspens"],
    "properties": {
        "synthese": {"type": "string"},
        "decisions": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["date", "intitule", "texte"],
            "properties": {"date": {"type": "string", "description": "AAAA-MM-JJ ou vide"},
                           "intitule": {"type": "string"}, "texte": {"type": "string"}}}},
        "questions_syndic": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["date", "question", "reponses", "relances", "statut"],
            "properties": {
                "date": {"type": "string"}, "question": {"type": "string"},
                "reponses": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["date", "texte"],
                    "properties": {"date": {"type": "string"}, "texte": {"type": "string"}}}},
                "relances": {"type": "array", "items": {"type": "string"}},
                "statut": {"type": "string", "enum": ["repondue", "sans_reponse", "a_relancer"]}}}},
        "sujets_en_suspens": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["titre", "texte"],
            "properties": {"titre": {"type": "string"}, "texte": {"type": "string"}}}},
    },
}


def _jour(valeur):
    try:
        return date.fromisoformat((valeur or "")[:10])
    except ValueError:
        return None


def trier(imp):
    from apps.assistant.client import appeler

    existants = list(Dossier.objects.filter(archive=False).exclude(titre="Conseil syndical")
                     .values_list("titre", flat=True))
    proposes = set()
    convs = list(imp.conversations.filter(lot__isnull=True, ecartee=False))
    for i in range(0, len(convs), PAR_PAQUET):
        _verifier_budget(imp)
        paquet = convs[i:i + PAR_PAQUET]
        lignes = [f"id={c.pk} | {c.debut:%m/%Y} | {c.nb_mails} mails | {'avec le syndic | ' if c.avec_syndic else ''}"
                  f"objet : {c.sujet} | début : {c.texte[:500]!r}" for c in paquet]
        r = appeler("historique_tri", [{"type": "text", "text": (
            "Voici des conversations par mail d'un membre du conseil syndical d'une copropriété. Pour chacune, dis si "
            "elle est hors sujet (personnelle, publicité, sans rapport avec la copropriété) et sinon range-la dans un "
            "dossier au nom court et simple (2 à 4 mots, par exemple « Ascenseur », « Ravalement », « Contrat de "
            "ménage »). Réutilise de préférence ces dossiers : "
            f"{', '.join(sorted(set(existants) | proposes)) or '(aucun)'}.\n\n" + "\n".join(lignes))}],
            schema=SCHEMA_TRI, ponctuel=True, modele=MODELE_TRI, effort="low")
        decisions = {x["id"]: x for x in r.get("conversations", [])}
        for c in paquet:
            x = decisions.get(c.pk)
            if not x:
                continue
            if x["hors_sujet"] or not x["dossier"].strip():
                c.ecartee, c.texte = True, ""  # rien n'est gardé d'un mail hors sujet
                c.save(update_fields=["ecartee", "texte"])
                continue
            titre = x["dossier"].strip()[:120]
            proposes.add(titre)
            lot, _ = Lot.objects.get_or_create(origine=imp, titre=titre, statut=Lot.A_VERIFIER, defaults={
                "dossier": Dossier.objects.filter(titre__iexact=titre).first()})
            c.lot = lot
            c.save(update_fields=["lot"])
    for lot in imp.lots.all():
        convs = lot.conversations.all()
        lot.debut = min((c.debut for c in convs if c.debut), default=None)
        lot.fin = max((c.fin for c in convs if c.fin), default=None)
        lot.save(update_fields=["debut", "fin"])
        PieceImportee.objects.filter(conversation__lot=lot).update(lot=lot)


def synthetiser(lot):
    from apps.assistant.client import appeler

    _verifier_budget(lot.origine)
    convs = list(lot.conversations.filter(ecartee=False))
    part = max(2000, TAILLE_LOT // max(1, len(convs)))
    corps = "\n\n".join(f"=== Conversation « {c.sujet} » ({c.nb_mails} mails{', avec le syndic' if c.avec_syndic else ''})"
                        f" ===\n{c.texte[:part]}" for c in convs)
    membres = ", ".join(m.nom_complet for m in Membre.objects.filter(is_active=True, est_assistant=False))
    r = appeler("historique_synthese", [{"type": "text", "text": (
        f"Voici les échanges par mail des dernières années sur le dossier « {lot.titre} » d'une copropriété. "
        "Rédige pour les membres du conseil syndical :\n"
        "1. synthese : chronologie datée, positions exprimées, décisions prises, questions restées ouvertes. Ton "
        "neutre et factuel, même si les échanges ont été vifs ; ne mets personne en cause et n'attribue pas "
        "d'intentions. Phrases courtes, mots simples. Les personnes extérieures sont désignées par leur rôle (le "
        "syndic, l'entreprise, un copropriétaire), sans coordonnées.\n"
        "2. decisions : les décisions du conseil clairement prises dans ces échanges (pas les simples avis).\n"
        "3. questions_syndic : les questions posées au syndic, avec ses réponses et les relances, et un statut.\n"
        "4. sujets_en_suspens : ce qui reste à traiter aujourd'hui.\n"
        f"Membres actuels du conseil, à nommer ainsi quand ce sont eux : {membres or '(non renseigné)'}.\n"
        "Dates au format AAAA-MM-JJ. N'invente rien : si une information manque, laisse vide.\n\n" + corps)}],
        schema=SCHEMA_SYNTHESE, ponctuel=True)
    lot.synthese = r.get("synthese", "").strip()
    lot.save(update_fields=["synthese"])
    lot.elements.all().delete()
    for d in r.get("decisions", []):
        Element.objects.create(lot=lot, type=Element.DECISION, date=_jour(d["date"]), titre=d["intitule"][:250],
                               texte=d["texte"])
    for q in r.get("questions_syndic", []):
        Element.objects.create(lot=lot, type=Element.QUESTION, date=_jour(q["date"]), titre=q["question"][:250],
                               texte=q["question"], details={"reponses": q["reponses"], "relances": q["relances"],
                                                             "statut": q["statut"]})
    for s in r.get("sujets_en_suspens", []):
        Element.objects.create(lot=lot, type=Element.SUJET, titre=s["titre"][:250], texte=s["texte"])


def analyser(import_id):
    """Tâche de fond : tri des conversations, puis une synthèse par dossier."""
    from apps.assistant.client import AssistantIndisponible

    imp = Import.objects.get(pk=import_id)
    try:
        trier(imp)
        for lot in imp.lots.filter(statut=Lot.A_VERIFIER, synthese=""):
            synthetiser(lot)
        imp.statut, imp.erreur = Import.A_VERIFIER, ""
    except AssistantIndisponible as e:
        imp.statut, imp.erreur = Import.A_VERIFIER, str(e)
    imp.save(update_fields=["statut", "erreur"])


def lancer_analyse(imp, membre, budget=None):
    from django_q.tasks import async_task

    if imp.statut != Import.PREPARE:
        raise RegleNonRespectee("L'analyse a déjà été lancée.")
    imp.statut, imp.lance_par = Import.ANALYSE, membre
    imp.budget_eur = budget if budget is not None else max(Decimal("1"), (imp.estimation_eur * Decimal("1.5")).quantize(Decimal("0.01")))
    imp.save(update_fields=["statut", "lance_par", "budget_eur"])
    Journal.noter(membre, "historique_analyse", f"{imp} : budget {imp.budget_eur} €")
    async_task(analyser, imp.pk)


# --- Validation et publication ----------------------------------------------------------------------

@transaction.atomic
def soumettre(lots, membre):
    lots = [l for l in lots if l.statut == Lot.A_VERIFIER]
    if not lots:
        raise RegleNonRespectee("Choisissez au moins un dossier vérifié.")
    d = discussion_systeme("Historique : validations", auteur=membre)
    texte = ("Dossiers de l'historique à publier (synthèses, décisions reconstituées, échanges avec le syndic) :\n"
             + "\n".join(f"- {l.titre}" for l in lots))
    prop = valider_en_72h(d, membre, f"Publier l'historique de {len(lots)} dossier{'s' if len(lots) > 1 else ''}",
                          texte, objet=("historique", None))
    Lot.objects.filter(pk__in=[l.pk for l in lots]).update(statut=Lot.VALIDATION, validation=prop)
    return prop


def _apres_validation(sender, proposition, **kw):
    if proposition.objet_type != "historique":
        return
    for lot in Lot.objects.filter(validation=proposition, statut=Lot.VALIDATION):
        if proposition.statut == Proposition.ADOPTEE:
            publier(lot)
        elif proposition.statut != Proposition.OUVERTE:
            lot.statut = Lot.A_VERIFIER
            lot.save(update_fields=["statut"])


proposition_cloturee.connect(_apres_validation, dispatch_uid="historique_validation")


def _numero_h(annee):
    dernier = DecisionHistorique.objects.select_for_update().filter(annee=annee).order_by("-rang").first()
    rang = (dernier.rang + 1) if dernier else 1
    return rang, f"H-{annee}-{rang:03d}"


@transaction.atomic
def publier(lot):
    """Publie un dossier validé. Aucun mail, aucune notification."""
    from apps.assistant.fonctions import publier as publier_message
    from apps.suivi.models import Sujet
    from apps.syndic.models import Echange, Question
    from apps.syndic.services import numero_suivant

    assistant = Membre.assistant()
    dossier = lot.dossier or Dossier.objects.filter(titre__iexact=lot.titre).first() or \
        Dossier.objects.create(titre=lot.titre)
    periode = ""
    if lot.debut and lot.fin:
        periode = f" ({lot.debut:%m/%Y} à {lot.fin:%m/%Y})"
    disc = Discussion.objects.create(titre=f"Historique importé{periode}", dossier=dossier, auteur=assistant,
                                     etiquettes="importé")
    publier_message(disc, f"Importé — synthèse reconstituée à partir des archives{periode}.\n\n{lot.synthese}",
                    avertissement=False)
    for e in lot.elements.filter(garde=True):
        if e.type == Element.DECISION:
            annee = (e.date or lot.fin or timezone.localdate()).year
            rang, numero = _numero_h(annee)
            DecisionHistorique.objects.create(numero=numero, annee=annee, rang=rang, date=e.date, dossier=dossier,
                                              intitule=e.titre, texte=e.texte, lot=lot)
        elif e.type == Element.QUESTION:
            statut = e.details.get("statut")
            q = Question.objects.create(
                numero=numero_suivant("Q", Question, annee=(e.date or lot.fin or timezone.localdate()).year),
                texte=e.texte, dossier=dossier, discussion=disc, auteur=assistant, importee=True,
                statut=Question.ENVOYEE if statut == "a_relancer" else Question.CLOSE,
                validee_par="Importée (historique)" + (" : restée sans réponse" if statut == "sans_reponse" else ""),
                envoyee_le=_debut_jour(e.date))
            Echange.objects.create(question=q, type=Echange.QUESTION, texte=e.texte, auteur=assistant,
                                   le=_debut_jour(e.date) or timezone.now())
            for r in e.details.get("reponses", []):
                Echange.objects.create(question=q, type=Echange.REPONSE, texte=r["texte"], expediteur_externe="Syndic",
                                       le=_debut_jour(_jour(r["date"])) or timezone.now())
            for rel in e.details.get("relances", []):
                Echange.objects.create(question=q, type=Echange.RELANCE, texte="Relance (historique)",
                                       auteur=assistant, le=_debut_jour(_jour(rel)) or timezone.now())
        else:
            Sujet.objects.create(titre=e.titre, description=e.texte, source="import", cree_par=assistant)
    lot.conversations.update(texte="")  # les mails ne restent pas dans l'appli
    lot.dossier, lot.statut, lot.publie_le = dossier, Lot.PUBLIE, timezone.now()
    lot.save(update_fields=["dossier", "statut", "publie_le"])
    Journal.noter(None, "historique_publie", lot.titre)
    _terminer_si_fini(lot.origine)


def _debut_jour(jour):
    if not jour:
        return None
    from datetime import datetime, time
    return timezone.make_aware(datetime.combine(jour, time(9, 0)))


def ecarter(lot, membre):
    lot.statut = Lot.ECARTE
    lot.save(update_fields=["statut"])
    lot.conversations.update(texte="")
    Journal.noter(membre, "historique_ecarte", lot.titre)
    _terminer_si_fini(lot.origine)


def _terminer_si_fini(imp):
    if imp.statut == Import.A_VERIFIER and not imp.lots.filter(statut__in=[Lot.A_VERIFIER, Lot.VALIDATION]).exists():
        imp.statut = Import.TERMINE
        imp.save(update_fields=["statut"])
        imp.conversations.update(texte="")


def ranger_piece(piece, membre, titre, categorie, dossier=None):
    from apps.devis.models import Document, extraire_texte

    doc = Document(titre=(titre or piece.nom)[:200], categorie=categorie or "autre", type_mime=piece.type_mime,
                   date_document=piece.date, dossier=dossier or (piece.lot.dossier if piece.lot else None),
                   ajoute_par=membre, importe=True)
    with piece.fichier.open("rb") as f:
        doc.fichier.save(Path(piece.fichier.name).name, ContentFile(f.read()), save=False)
    if piece.type_mime == "application/pdf":
        doc.texte = extraire_texte(doc.fichier)
    doc.save()
    piece.fichier.delete(save=False)
    piece.statut = "range"
    piece.save(update_fields=["statut", "fichier"])
    return doc


def ecarter_piece(piece):
    piece.fichier.delete(save=False)
    piece.statut = "ecarte"
    piece.save(update_fields=["statut", "fichier"])
