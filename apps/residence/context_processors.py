from .models import Reglages

ONGLETS = {
    "accueil": "accueil",
    "discussions": "discussions", "discussion": "discussions", "nouvelle_discussion": "discussions",
    "dossiers": "discussions", "proposer": "discussions",
    "syndic": "syndic", "question": "syndic", "nouvelle_question": "syndic", "envoyer_syndic": "syndic",
    "bordereaux": "syndic",
    "registre": "decisions", "decision": "decisions",
    "menu": "menu", "reglages": "menu", "membres": "menu", "aide": "menu", "a_voter": "menu",
}


def residence(request):
    membre = getattr(request, "user", None)
    affichage, taille = "simple", "grande"
    if membre is not None and membre.is_authenticated:
        affichage, taille = membre.affichage, membre.taille_texte
    nom = getattr(getattr(request, "resolver_match", None), "url_name", None)
    return {"reglages": Reglages.actuels(), "affichage": affichage, "taille_texte": taille,
            "onglet": ONGLETS.get(nom, "")}
