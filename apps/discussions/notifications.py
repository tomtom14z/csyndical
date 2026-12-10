from apps.accounts.models import Membre
from apps.residence.emails import programmer


def notifier_message(message):
    """Prévient à chaque message ceux qui l'ont choisi (email ou téléphone, selon leur réglage).

    Une mention @Prénom prévient toujours la personne citée.
    """
    d = message.discussion
    texte_bas = message.texte.lower()
    for membre in Membre.objects.filter(is_active=True).exclude(pk=message.auteur_id):
        mentionne = f"@{membre.prenom.lower()}" in texte_bas
        if membre.notif_frequence != "chaque" and not mentionne:
            continue
        extrait = message.texte[:60] + ("…" if len(message.texte) > 60 else "")
        programmer(membre, f"[{d.dossier}] {message.auteur.prenom} : {extrait}", "nouveau_message",
                   {"message_id": message.pk, "mention": mentionne}, repere=d.repere)
