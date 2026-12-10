from apps.accounts.models import Membre
from apps.residence.emails import programmer


def notifier_message(message):
    """Email à chaque message pour ceux qui l'ont choisi (le résumé quotidien arrive au lot 3).

    Une mention @Prénom prévient toujours la personne citée.
    """
    d = message.discussion
    texte_bas = message.texte.lower()
    for membre in Membre.objects.filter(is_active=True).exclude(pk=message.auteur_id):
        mentionne = f"@{membre.prenom.lower()}" in texte_bas
        if membre.notif_canal == "telephone" and not mentionne:
            continue  # notifications sur l'appareil : lot 5
        if membre.notif_frequence != "chaque" and not mentionne:
            continue
        extrait = message.texte[:60] + ("…" if len(message.texte) > 60 else "")
        programmer(membre, f"[{d.dossier}] {message.auteur.prenom} : {extrait}", "nouveau_message",
                   {"message_id": message.pk}, repere=d.repere)
