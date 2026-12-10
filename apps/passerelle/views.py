from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.discussions.models import Discussion, Dossier, Message
from apps.residence.models import Journal

from .models import MailRecu


def a_trier(request):
    if request.method == "POST":
        recu = get_object_or_404(MailRecu, pk=request.POST.get("mail"), statut=MailRecu.QUARANTAINE)
        action = request.POST.get("action")
        if action == "ignorer":
            recu.statut, recu.resultat = MailRecu.IGNORE, f"Ignoré par {request.user.prenom}"
        elif action == "question":
            from apps.syndic.models import Question
            from apps.syndic.services import enregistrer_reponse_syndic
            q = Question.objects.filter(numero=request.POST.get("numero", "").strip().upper()).first()
            if not q:
                messages.error(request, "Numéro de question introuvable.")
                return redirect("a_trier")
            enregistrer_reponse_syndic([q], recu.texte_nettoye or recu.texte, recu.expediteur, recu.pieces,
                                       recu.message_id)
            recu.statut, recu.resultat = MailRecu.TRAITE, f"Rattaché à {q.numero} par {request.user.prenom}"
        elif action == "publier":
            d = Discussion.objects.filter(pk=request.POST.get("discussion") or 0).first()
            if not d:
                dossier, _ = Dossier.objects.get_or_create(titre="À trier")
                d = Discussion.objects.create(titre=recu.sujet[:160] or "Mail reçu", dossier=dossier, auteur=request.user)
            Message.objects.create(discussion=d, auteur=request.user, par_email=True,
                                   texte=f"Mail reçu de {recu.expediteur} :\n\n{recu.texte_nettoye or recu.texte}")
            d.derniere_activite = timezone.now()
            d.save(update_fields=["derniere_activite"])
            recu.statut, recu.resultat = MailRecu.TRAITE, f"Publié dans {d.repere} par {request.user.prenom}"
        recu.save()
        Journal.noter(request.user, "mail_trie", recu.resultat)
        return redirect("a_trier")
    return render(request, "passerelle/a_trier.html", {
        "mails": MailRecu.objects.filter(statut=MailRecu.QUARANTAINE),
        "recents": MailRecu.objects.exclude(statut=MailRecu.QUARANTAINE)[:30],
        "discussions": Discussion.objects.exclude(statut="clos")[:50]})
