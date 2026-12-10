from django.utils import timezone

from apps.accounts.models import Membre
from apps.discussions.models import Message
from apps.residence.emails import programmer
from apps.votes.models import JetonVote, Proposition


def resume_quotidien():
    """Tâche du soir : un seul mail par jour, en tête ce qui attend une action de la personne."""
    maintenant = timezone.now()
    for membre in Membre.objects.filter(is_active=True, notif_frequence="jour").exclude(notif_canal="telephone"):
        depuis = membre.dernier_resume or maintenant - timezone.timedelta(days=1)
        nouveaux = (Message.objects.filter(cree_le__gt=depuis, retire_le__isnull=True).exclude(auteur=membre)
                    .select_related("discussion__dossier", "auteur").order_by("discussion__dossier__titre", "cree_le"))
        a_voter = Proposition.objects.filter(statut=Proposition.OUVERTE).exclude(votes__membre=membre)
        membre.dernier_resume = maintenant
        membre.save(update_fields=["dernier_resume"])
        if not nouveaux and not a_voter:
            continue
        dossiers = {}
        for m in nouveaux:
            dossiers.setdefault(str(m.discussion.dossier), []).append(
                {"auteur": m.auteur.prenom, "texte": m.texte[:300], "titre": m.discussion.titre,
                 "url": m.discussion.get_absolute_url()})
        votes = [{"titre": p.titre, "echeance": p.echeance, "url": p.get_absolute_url(),
                  "jeton": JetonVote.creer(p, membre)} for p in a_voter]
        programmer(membre, f"Les nouvelles du conseil syndical ({len(nouveaux)} message{'s' if len(nouveaux) > 1 else ''})",
                   "resume_quotidien", {"dossiers": dossiers, "votes": votes})
