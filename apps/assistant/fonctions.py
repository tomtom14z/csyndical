"""Ce que fait l'assistant. Tout ce qu'il produit est publié dans une discussion, signé « Assistant »."""
import logging
from decimal import Decimal, InvalidOperation

from django.utils import timezone

from apps.accounts.models import Membre
from apps.discussions.models import Discussion, Message

from .client import AVERTISSEMENT, AssistantIndisponible, appeler, document_pdf, image

log = logging.getLogger(__name__)


def publier(discussion, texte, avertissement=True):
    if avertissement:
        texte = f"{AVERTISSEMENT}\n\n{texte}"
    m = Message.objects.create(discussion=discussion, auteur=Membre.assistant(), texte=texte)
    discussion.derniere_activite = m.cree_le
    discussion.save(update_fields=["derniere_activite"])
    return m


def _membre(membre_id):
    return Membre.objects.filter(pk=membre_id).first() if membre_id else None


def _fil_en_texte(discussion, limite=150):
    msgs = discussion.messages.filter(retire_le__isnull=True).select_related("auteur").order_by("-cree_le")[:limite]
    lignes = [f"[message {m.pk}, {m.cree_le:%d/%m/%Y}] {m.auteur.prenom} : {m.texte}" for m in reversed(list(msgs))]
    return "\n".join(lignes)


def _securise(fonction):
    """En tâche de fond : une erreur de l'assistant est publiée en clair, jamais perdue."""
    def enveloppe(*args, **kw):
        try:
            return fonction(*args, **kw)
        except AssistantIndisponible as e:
            d = Discussion.objects.filter(pk=kw.get("discussion_id")).first()
            if d:
                publier(d, str(e), avertissement=False)
    enveloppe.__name__ = fonction.__name__
    return enveloppe


# --- Devis et factures ---------------------------------------------------------

SCHEMA_DEVIS = {
    "type": "object",
    "additionalProperties": False,
    "required": ["fournisseur", "siret", "objet", "date", "validite", "montant_ht", "tva", "taux_tva",
                 "montant_ttc", "acompte", "delai", "garanties", "conditions_paiement", "lignes", "calculs_justes",
                 "points_de_vigilance", "resume"],
    "properties": {
        "fournisseur": {"type": "string"},
        "siret": {"type": "string"},
        "objet": {"type": "string"},
        "date": {"type": "string", "description": "AAAA-MM-JJ ou vide"},
        "validite": {"type": "string"},
        "montant_ht": {"type": "string", "description": "Nombre avec un point décimal, ou vide"},
        "tva": {"type": "string"},
        "taux_tva": {"type": "string"},
        "montant_ttc": {"type": "string"},
        "acompte": {"type": "string"},
        "delai": {"type": "string"},
        "garanties": {"type": "string"},
        "conditions_paiement": {"type": "string"},
        "lignes": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["libelle", "quantite", "montant_ht"],
            "properties": {"libelle": {"type": "string"}, "quantite": {"type": "string"},
                           "montant_ht": {"type": "string"}}}},
        "calculs_justes": {"type": "boolean"},
        "points_de_vigilance": {"type": "array", "items": {"type": "string"},
                                "description": "Erreurs de calcul, TVA, mentions manquantes, acompte, à clarifier"},
        "resume": {"type": "string", "description": "2 ou 3 phrases simples"},
    },
}


def _decimal(v):
    try:
        return Decimal(str(v).replace(" ", "").replace(",", ".")) if str(v).strip() else None
    except InvalidOperation:
        return None


def _bloc_fichier(devis):
    if devis.est_pdf:
        return document_pdf(devis.fichier, str(devis))
    if devis.type_mime.startswith("image/"):
        return image(devis.fichier, devis.type_mime)
    raise AssistantIndisponible("L'assistant ne lit que les PDF et les photos.")


@_securise
def analyser_devis(devis_id, membre_id=None, discussion_id=None):
    from apps.devis.models import Devis, Prestataire

    d = Devis.objects.get(pk=devis_id)
    consigne = ("Lis ce document. Remplis la fiche. Vérifie les calculs (lignes, total HT, TVA, TTC) et le taux de "
                "TVA (10 % pour l'entretien et la rénovation de logements de plus de 2 ans, 5,5 % pour certains "
                "travaux d'économie d'énergie, 20 % sinon). Relève les mentions manquantes (assurance décennale "
                "pour des travaux, SIRET, validité), l'acompte demandé et les points à clarifier.")
    if d.type == Devis.FACTURE and d.devis_accepte:
        consigne += ("\nC'est une facture. Compare-la au devis accepté ci-dessous : écarts de montant, travaux non "
                     "prévus, avenants. Mets chaque écart dans les points de vigilance.\nDevis accepté : "
                     f"{d.devis_accepte.objet}, {d.devis_accepte.montant_ttc} € TTC, lignes : {d.devis_accepte.lignes}")
    r = appeler("analyse_facture" if d.type == Devis.FACTURE else "analyse_devis",
                [_bloc_fichier(d), {"type": "text", "text": consigne}], membre=_membre(membre_id),
                schema=SCHEMA_DEVIS)
    if not d.prestataire and r["fournisseur"]:
        d.prestataire, _ = Prestataire.objects.get_or_create(nom=r["fournisseur"].strip()[:160],
                                                             defaults={"siret": r["siret"][:20]})
    d.objet = d.objet or r["objet"][:250]
    try:
        d.date_document = d.date_document or (r["date"] and timezone.datetime.fromisoformat(r["date"]).date())
    except ValueError:
        pass
    for champ in ("validite", "taux_tva", "acompte", "delai", "garanties", "conditions_paiement"):
        setattr(d, champ, getattr(d, champ) or r[champ][:250 if champ not in ("garanties", "conditions_paiement") else 5000])
    for champ in ("montant_ht", "tva", "montant_ttc"):
        if getattr(d, champ) is None:
            setattr(d, champ, _decimal(r[champ]))
    d.lignes = d.lignes or r["lignes"]
    d.analyse = {"calculs_justes": r["calculs_justes"], "points": r["points_de_vigilance"], "resume": r["resume"],
                 "le": timezone.now().isoformat()}
    d.save()
    if d.discussion:
        points = "\n".join(f"- {p}" for p in r["points_de_vigilance"]) or "- Rien de particulier."
        publier(d.discussion, f"**{d}** : {d.montant_ttc or '?'} € TTC.\n{r['resume']}\n"
                              f"- {'Les calculs sont justes.' if r['calculs_justes'] else 'Attention : erreur de calcul.'}"
                              f"\n{points}\n\nFiche à vérifier par un membre : {d.get_absolute_url()}")


@_securise
def comparer_devis(dossier_id, membre_id=None, discussion_id=None):
    from apps.devis.models import Devis

    devis = list(Devis.objects.filter(dossier_id=dossier_id, type=Devis.DEVIS).exclude(statut="ecarte")
                 .select_related("prestataire"))
    if len(devis) < 2:
        raise AssistantIndisponible("Il faut au moins deux devis dans ce dossier pour les comparer.")
    fiches = "\n\n".join(
        f"Devis {i + 1} : {d.prestataire or '?'} — {d.objet}\nTTC {d.montant_ttc} €, HT {d.montant_ht} €, "
        f"acompte {d.acompte}, délai {d.delai}, garanties {d.garanties}\nLignes : {d.lignes}\n"
        f"Points relevés : {d.analyse.get('points', [])}" for i, d in enumerate(devis))
    texte = appeler("comparatif", [{"type": "text", "text": (
        "Compare ces devis d'un même dossier de copropriété. Fais un tableau simple poste par poste (lignes "
        "commençant par « - »), puis les points de vigilance, puis une recommandation motivée en quelques phrases. "
        "Tu peux chercher sur internet des prix de référence publics, en citant tes sources ; n'y publie aucune "
        "donnée du conseil syndical. La décision reste au vote des membres.\n\n" + fiches)}],
        membre=_membre(membre_id), recherche_web=True, effort="high")
    publier(Discussion.objects.get(pk=discussion_id), texte)


# --- Discussions -------------------------------------------------------------------

@_securise
def resumer(discussion_id=None, membre_id=None):
    d = Discussion.objects.get(pk=discussion_id)
    texte = appeler("resume", [{"type": "text", "text": (
        "Fais une synthèse neutre de cette discussion : le sujet, les positions exprimées (toutes, sans attribuer "
        "d'intentions), ce qui est décidé ou proposé, ce qui reste ouvert. Cite les messages par leur numéro.\n\n"
        + _fil_en_texte(d))}], membre=_membre(membre_id))
    publier(d, texte)


SCHEMA_QUESTIONS = {
    "type": "object", "additionalProperties": False, "required": ["questions"],
    "properties": {"questions": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["question", "contexte", "message"],
        "properties": {"question": {"type": "string"}, "contexte": {"type": "string"},
                       "message": {"type": "integer", "description": "Numéro du message source, 0 si aucun"}}}}},
}


@_securise
def reperer_questions(discussion_id=None, membre_id=None):
    """Questions restées sans réponse qui concernent le syndic : proposées en brouillon au panier."""
    d = Discussion.objects.get(pk=discussion_id)
    r = appeler("reperage_questions", [{"type": "text", "text": (
        "Repère dans cette discussion les questions qui s'adressent au syndic et restent sans réponse. "
        "Reformule chacune clairement et poliment, avec le contexte utile au syndic (sans citer les membres ni "
        "les échanges internes).\n\n" + _fil_en_texte(d))}], membre=_membre(membre_id), schema=SCHEMA_QUESTIONS)
    questions = r["questions"]
    if not questions:
        publier(d, "Je n'ai pas trouvé de question pour le syndic dans cette discussion.")
        return
    try:
        from apps.syndic.services import brouillon_depuis_assistant
    except ImportError:
        brouillon_depuis_assistant = None
    lignes = []
    for q in questions:
        if brouillon_depuis_assistant:
            brouillon_depuis_assistant(d, q["question"], q["contexte"], q["message"])
        lignes.append(f"- {q['question']}")
    publier(d, "Questions pour le syndic repérées (ajoutées en brouillon au panier, à relire) :\n" + "\n".join(lignes))


def _documents_pertinents(question, limite=3):
    from django.contrib.postgres.search import SearchQuery, SearchRank, SearchVector

    from apps.devis.models import Document

    qs = Document.objects.filter(nouvelle_version__isnull=True)
    trouves = list(qs.annotate(rang=SearchRank(SearchVector("titre", "texte", config="french"),
                                               SearchQuery(question, config="french", search_type="websearch")))
                   .filter(rang__gt=0).order_by("-rang")[:limite])
    if not trouves:
        trouves = list(qs.filter(categorie="reglement")[:1])
    return [d for d in trouves if d.est_pdf]


@_securise
def repondre(message_id, discussion_id=None):
    """Réponse à « @assistant … » dans une discussion, en s'appuyant sur la bibliothèque."""
    m = Message.objects.select_related("discussion", "auteur").get(pk=message_id)
    d = m.discussion
    question = m.texte.replace("@assistant", "").strip()
    bas = question.lower()
    if bas.startswith(("résume", "resume")):
        return resumer(discussion_id=d.pk, membre_id=m.auteur_id)
    if bas.startswith("compare"):
        return comparer_devis(d.dossier_id, membre_id=m.auteur_id, discussion_id=d.pk)
    if bas.startswith(("questions", "repère", "repere")):
        return reperer_questions(discussion_id=d.pk, membre_id=m.auteur_id)
    docs = _documents_pertinents(question)
    contenu = [document_pdf(doc.fichier, doc.titre) for doc in docs]
    contenu.append({"type": "text", "text": (
        f"Documents joints : {', '.join(doc.titre for doc in docs) or 'aucun'}.\n"
        f"Discussion en cours :\n{_fil_en_texte(d, 40)}\n\nQuestion de {m.auteur.prenom} : {question}\n\n"
        "Réponds en t'appuyant sur les documents (cite le document et la page). Tu peux chercher sur internet "
        "des informations publiques (réglementation, prix), en citant tes sources, sans y publier de données du CS.")})
    texte = appeler("question", contenu, membre=m.auteur, recherche_web=True)
    publier(d, texte)


def lancer(fonction, *args, **kw):
    """Met une tâche de l'assistant en file d'attente."""
    from django_q.tasks import async_task

    async_task(f"apps.assistant.fonctions.{fonction}", *args, **kw)
