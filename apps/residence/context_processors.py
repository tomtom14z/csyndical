from .models import Reglages

ONGLETS = {
    "accueil": "accueil",
    "discussions": "discussions", "discussion": "discussions", "nouvelle_discussion": "discussions",
    "dossiers": "discussions", "proposer": "discussions",
    "syndic": "syndic", "question": "syndic", "nouvelle_question": "syndic", "envoyer_syndic": "syndic",
    "bordereaux": "syndic",
    "registre": "decisions", "decision": "decisions",
    "suivi": "menu", "dossier": "menu", "sujet": "menu", "signaler": "menu", "actions": "menu",
    "echeancier": "menu", "dossiers_ag": "menu", "reunions": "menu", "reunion": "menu", "seance": "menu",
    "compte_rendu": "menu", "contrats": "menu", "contrat": "menu", "ajouter_contrat": "menu",
    "modifier_contrat": "menu", "historique": "menu", "historique_lot": "menu", "historique_pieces": "menu", "tableau_syndic": "syndic",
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
