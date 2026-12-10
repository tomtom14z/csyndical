"""Modèle local (par exemple avec Ollama sur un Mac ou un serveur de la maison) : gratuit, sans envoi de
données à l'extérieur. Il est essayé en premier pour chaque tâche ; le modèle payant ne sert que pour les
tâches qu'un administrateur a explicitement autorisées."""
import base64
import io
import json

import httpx
from django.conf import settings


class ModeleLocalIndisponible(Exception):
    pass


def configure():
    return bool(settings.ASSISTANT_LOCAL_URL and settings.ASSISTANT_LOCAL_MODELE)


def _texte_pdf(bloc):
    from pypdf import PdfReader

    try:
        donnees = base64.standard_b64decode(bloc["source"]["data"])
        lecteur = PdfReader(io.BytesIO(donnees))
        pages = [f"[page {i}]\n{p.extract_text() or ''}" for i, p in enumerate(lecteur.pages, 1)]
        texte = "\n".join(pages).strip()
    except Exception:
        texte = ""
    return texte or "(document scanné : le modèle local ne sait pas le lire)"


def preparer(consignes, contenu, schema=None, recherche_web=False):
    """Convertit une demande prévue pour Claude en demande pour le modèle local."""
    textes, images = [], []
    for b in contenu:
        if b.get("type") == "text":
            textes.append(b["text"])
        elif b.get("type") == "document":
            textes.append(f"--- Document « {b.get('title', '')} » ---\n{_texte_pdf(b)}")
        elif b.get("type") == "image":
            images.append(b["source"]["data"])
    texte = "\n\n".join(textes)
    limite = settings.ASSISTANT_LOCAL_CONTEXTE * 3 - 8000  # environ 3 caractères par jeton, marge pour la réponse
    coupe = len(texte) > limite
    if coupe:
        texte = texte[:max(limite, 2000)] + "\n\n[… la suite est coupée : trop longue pour le modèle local]"
    systeme = consignes
    if recherche_web:
        systeme += " Tu n'as pas accès à internet : dis-le si une information de prix ou de réglementation manque."
    if schema:
        systeme += " Réponds uniquement par un objet JSON valide qui respecte le schéma demandé."
    message = {"role": "user", "content": texte}
    if images and settings.ASSISTANT_LOCAL_IMAGES:
        message["images"] = images
    corps = {"model": settings.ASSISTANT_LOCAL_MODELE, "stream": False,
             "messages": [{"role": "system", "content": systeme}, message],
             "options": {"num_ctx": settings.ASSISTANT_LOCAL_CONTEXTE, "temperature": 0.3}}
    if schema:
        corps["format"] = schema
    return corps, coupe


def appeler(consignes, contenu, schema=None, recherche_web=False):
    """Renvoie (texte, jetons_entree, jetons_sortie, nom_du_modele, texte_coupe)."""
    corps, coupe = preparer(consignes, contenu, schema, recherche_web)
    url = settings.ASSISTANT_LOCAL_URL.rstrip("/") + "/api/chat"
    try:
        r = httpx.post(url, json=corps, timeout=httpx.Timeout(900, connect=10))
        r.raise_for_status()
        donnees = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise ModeleLocalIndisponible(f"Le modèle local ne répond pas ({type(e).__name__}).") from e
    texte = (donnees.get("message") or {}).get("content", "").strip()
    if schema:
        try:
            json.loads(texte)
        except ValueError as e:
            raise ModeleLocalIndisponible("Le modèle local a donné une réponse mal formée.") from e
    return (texte, donnees.get("prompt_eval_count") or 0, donnees.get("eval_count") or 0,
            donnees.get("model") or settings.ASSISTANT_LOCAL_MODELE, coupe)
