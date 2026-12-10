"""Appels à l'API d'Anthropic, avec journal et plafond de budget mensuel.

Le modèle se règle par la variable ASSISTANT_MODELE (Claude Opus 5.5 par défaut).
En cas de refus de sécurité, l'API relance la demande sur un autre modèle
(paramètre « fallbacks »), sans rien changer de notre côté.
"""
import base64
import json
import logging
from decimal import Decimal

import anthropic
from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from apps.residence.models import Reglages

from .models import RequeteIA

log = logging.getLogger(__name__)

# Prix en dollars par million de jetons (entrée, sortie).
PRIX = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
}

AVERTISSEMENT = "Analyse automatique, à vérifier — pas un avis juridique."

CONSIGNES = (
    "Tu es l'assistant du conseil syndical d'une copropriété en France. Tu écris en français simple, "
    "pour des personnes âgées peu à l'aise avec le numérique : phrases courtes, pas de jargon. "
    "Tu es neutre : tu présentes toutes les positions sans attribuer d'intentions à personne. "
    "Tu n'as aucun pouvoir de décision : tu ne votes pas et tu n'envoies rien au syndic. "
    "Cite toujours tes sources (document et page, ou message). Si une information manque, dis-le."
)


class AssistantIndisponible(Exception):
    pass


# Tâches de l'assistant. Chacune passe au modèle payant seulement après accord d'un administrateur.
TACHES = {
    "analyse_devis": ("Lire un devis", "0,10"),
    "analyse_facture": ("Contrôler une facture", "0,10"),
    "comparatif": ("Comparer des devis", "0,15"),
    "resume": ("Résumer une discussion", "0,05"),
    "reperage_questions": ("Repérer les questions pour le syndic", "0,05"),
    "question": ("Répondre quand on écrit @assistant", "0,05"),
    "lettre_coproprietaires": ("Lettre aux copropriétaires", "0,10"),
    "compte_rendu": ("Compte rendu de réunion", "0,30"),
    "rapport_ag": ("Rapport du conseil à l'AG", "0,10"),
    "historique_tri": ("Historique : trier les mails", "0,01 pour 60 conversations"),
    "historique_synthese": ("Historique : résumer chaque dossier", "0,50 par dossier"),
}


def payant_autorise(fonction):
    return settings.ASSISTANT_PAYANT_SANS_CONFIRMATION or fonction in (Reglages.actuels().taches_payantes or [])


def fournisseur(fonction):
    """« payant » si un administrateur l'a autorisé pour cette tâche, sinon « local »."""
    return "payant" if payant_autorise(fonction) else "local"


def depense_du_mois():
    debut = timezone.localdate().replace(day=1)
    total = RequeteIA.objects.filter(quand__date__gte=debut, ponctuel=False).aggregate(
        s=Sum("cout_eur"))["s"]
    return total or Decimal(0)


def etat_budget():
    r = Reglages.actuels()
    depense = depense_du_mois()
    plafond = Decimal(r.budget_ia_mensuel_eur)
    return {"depense": depense, "plafond": plafond, "pourcentage": int(depense * 100 / plafond) if plafond else 100,
            "actif": r.assistant_actif}


def verifier_disponible(ponctuel=False, fonction=None):
    from . import local

    r = Reglages.actuels()
    if not r.assistant_actif:
        raise AssistantIndisponible("L'assistant est désactivé par un administrateur.")
    if fournisseur(fonction) == "local":
        if not local.configure():
            raise AssistantIndisponible(
                "Aucun modèle local n'est installé. Un administrateur peut autoriser le modèle payant pour la tâche "
                f"« {TACHES.get(fonction, (fonction,))[0]} » (Menu > Assistant).")
        return
    if not getattr(settings, "ANTHROPIC_API_KEY", ""):
        raise AssistantIndisponible("Le modèle payant n'est pas configuré (clé d'accès manquante).")
    if not ponctuel and depense_du_mois() >= Decimal(r.budget_ia_mensuel_eur):
        raise AssistantIndisponible("Le budget mensuel de l'assistant est atteint. Il reprendra le mois prochain.")


def _client():
    return anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY, max_retries=2, timeout=300)


def document_pdf(fichier, titre=None):
    with fichier.open("rb") as f:
        data = base64.standard_b64encode(f.read()).decode()
    bloc = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": data}}
    if titre:
        bloc["title"] = titre
    return bloc


def image(fichier, type_mime):
    with fichier.open("rb") as f:
        data = base64.standard_b64encode(f.read()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": type_mime, "data": data}}


def appeler(fonction, contenu, membre=None, schema=None, recherche_web=False, ponctuel=False, effort="medium",
            consignes=CONSIGNES, modele=None):
    """Envoie une demande. `contenu` : liste de blocs (texte, documents). Renvoie le texte ou le JSON décodé.

    Le modèle local est utilisé, sauf pour les tâches qu'un administrateur a passées au modèle payant."""
    verifier_disponible(ponctuel, fonction)
    if fournisseur(fonction) == "local":
        return _appeler_local(fonction, contenu, membre, schema, recherche_web, ponctuel, consignes)
    modele = modele or settings.ASSISTANT_MODELE
    params = {
        "model": modele,
        "max_tokens": 16000,
        "system": consignes,
        "messages": [{"role": "user", "content": contenu}],
        "output_config": {"effort": effort},
        "betas": ["server-side-fallback-2026-07-01"],
        "fallbacks": "default",
    }
    if schema:
        params["output_config"]["format"] = {"type": "json_schema", "schema": schema}
    if recherche_web:
        params["tools"] = [{"type": "web_search_20260318", "name": "web_search", "max_uses": 3}]
    texte_demande = "\n".join(b.get("text", f"[{b.get('type')}]") for b in contenu)[:4000]
    journal = RequeteIA(membre=membre if getattr(membre, "pk", None) else None, fonction=fonction,
                        demande=texte_demande, modele=modele, ponctuel=ponctuel)
    try:
        reponse = _client().beta.messages.create(**params)
    except anthropic.APIStatusError as e:
        journal.erreur = f"{e.status_code} {e.message}"[:2000]
        journal.save()
        raise AssistantIndisponible("L'assistant n'a pas pu répondre. Réessayez plus tard.") from e
    except anthropic.APIConnectionError as e:
        journal.erreur = "Connexion impossible"
        journal.save()
        raise AssistantIndisponible("L'assistant n'est pas joignable pour le moment.") from e

    u = reponse.usage
    entree = (u.input_tokens or 0) + (getattr(u, "cache_read_input_tokens", 0) or 0) + \
        (getattr(u, "cache_creation_input_tokens", 0) or 0)
    sortie = u.output_tokens or 0
    pin, pout = PRIX.get(reponse.model, PRIX.get(modele, (5.0, 25.0)))
    usd = (entree * pin + sortie * pout) / 1_000_000
    journal.jetons_entree, journal.jetons_sortie = entree, sortie
    journal.cout_eur = Decimal(str(round(usd * settings.TAUX_USD_EUR, 4)))
    journal.modele = reponse.model

    if reponse.stop_reason == "refusal":
        journal.erreur = "Demande refusée par le modèle"
        journal.save()
        raise AssistantIndisponible("L'assistant n'a pas voulu traiter cette demande.")
    texte = "\n".join(b.text for b in reponse.content if b.type == "text").strip()
    journal.reponse = texte[:20000]
    journal.save()
    _alerte_budget()
    if schema:
        return json.loads(texte)
    return texte


def _appeler_local(fonction, contenu, membre, schema, recherche_web, ponctuel, consignes):
    from . import local

    texte_demande = "\n".join(b.get("text", f"[{b.get('type')}]") for b in contenu)[:4000]
    journal = RequeteIA(membre=membre if getattr(membre, "pk", None) else None, fonction=fonction,
                        demande=texte_demande, modele=f"local : {settings.ASSISTANT_LOCAL_MODELE}", ponctuel=ponctuel,
                        cout_eur=Decimal(0))
    try:
        texte, entree, sortie, nom, coupe = local.appeler(consignes, contenu, schema, recherche_web)
    except local.ModeleLocalIndisponible as e:
        journal.erreur = str(e)
        journal.save()
        raise AssistantIndisponible(
            f"{e} Réessayez plus tard, ou un administrateur peut autoriser le modèle payant pour la tâche "
            f"« {TACHES.get(fonction, (fonction,))[0]} » (Menu > Assistant).") from e
    journal.jetons_entree, journal.jetons_sortie, journal.modele = entree, sortie, f"local : {nom}"[:60]
    journal.reponse = texte[:20000]
    if coupe:
        journal.erreur = "Demande trop longue pour le modèle local : la fin a été coupée."
    journal.save()
    return json.loads(texte) if schema else texte


def _alerte_budget():
    """Prévient les administrateurs une fois quand 80 % du budget est dépassé."""
    from apps.accounts.models import Membre
    from apps.residence.emails import programmer

    r = Reglages.actuels()
    etat = etat_budget()
    mois = timezone.localdate().strftime("%Y-%m")
    if etat["pourcentage"] >= 80 and r.alerte_budget_mois != mois:
        r.alerte_budget_mois = mois
        r.save(update_fields=["alerte_budget_mois"])
        for admin in Membre.objects.filter(est_admin_technique=True, is_active=True):
            programmer(admin, "Assistant : 80 % du budget du mois est utilisé", "alerte_budget", {"etat": {
                "depense": str(etat["depense"]), "plafond": str(etat["plafond"])}})
