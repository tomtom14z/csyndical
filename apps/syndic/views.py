from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.discussions.models import Discussion, Dossier, Message
from apps.residence.models import Reglages
from apps.votes.models import Decision
from apps.votes.services import RegleNonRespectee

from . import services
from .models import Bordereau, Echange, Question

SECTIONS = [
    ("brouillon", "À relire", "Questions proposées, à relire avant validation"),
    ("validation", "En validation", "Les membres ont 72 h pour donner leur avis"),
    ("validee", "Prêtes à partir", "Le porte-parole les envoie une fois par semaine"),
    ("envoyee", "En attente de réponse", "Envoyées au syndic"),
    ("repondue", "Réponses reçues", "À discuter entre membres"),
]


def accueil(request):
    qs = Question.objects.select_related("dossier").exclude(statut=Question.CLOSE)
    sections = [(code, titre, aide, [q for q in qs if q.statut == code]) for code, titre, aide in SECTIONS]
    return render(request, "syndic/accueil.html", {
        "sections": sections, "stats": services.tableau_de_bord(),
        "peut_envoyer": services.peut_ecrire_au_syndic(request.user),
        "nb_pretes": sum(1 for q in qs if q.statut == Question.VALIDEE),
        "closes": Question.objects.filter(statut=Question.CLOSE)[:30] if request.GET.get("closes") else None,
    })


def nouvelle(request):
    message = Message.objects.select_related("discussion__dossier").filter(pk=request.GET.get("message") or 0).first()
    discussion = message.discussion if message else Discussion.objects.filter(pk=request.GET.get("discussion") or 0).first()
    erreur = None
    if request.method == "POST":
        texte = request.POST.get("texte", "").strip()
        dossier = Dossier.objects.filter(pk=request.POST.get("dossier") or 0).first() or (
            discussion.dossier if discussion else None)
        if not texte or not dossier:
            erreur = "Écrivez la question et choisissez un dossier."
        else:
            q = Question.objects.create(
                texte=texte, contexte=request.POST.get("contexte", "").strip(), dossier=dossier, discussion=discussion,
                message_source=message, auteur=request.user,
                priorite="urgente" if request.POST.get("urgente") else "normale",
                reponse_souhaitee_avant=request.POST.get("avant") or None)
            messages.success(request, "La question est dans le panier. Elle partira après validation par les membres.")
            return redirect(q)
    return render(request, "syndic/nouvelle.html", {"message": message, "discussion": discussion, "erreur": erreur,
                                                    "dossiers": Dossier.objects.filter(archive=False)})


def question(request, pk):
    q = get_object_or_404(Question.objects.select_related("dossier", "discussion"), pk=pk)
    erreur = None
    if request.method == "POST":
        action = request.POST.get("action")
        texte = request.POST.get("texte", "").strip()
        try:
            if action == "commenter" and texte:
                services.commenter(q, request.user, texte)
            elif action in ("relance", "reponse_cs") and texte:
                services.ecrire_au_syndic(q, request.user, texte, action)
                messages.success(request, "C'est envoyé au syndic.")
            elif action == "modifier" and q.statut == Question.BROUILLON and texte:
                q.texte, q.contexte = texte, request.POST.get("contexte", "").strip()
                q.save(update_fields=["texte", "contexte"])
            elif action == "clore":
                q.statut = Question.CLOSE
                q.save(update_fields=["statut"])
                messages.success(request, "La question est terminée.")
            elif action == "rouvrir":
                q.statut = Question.REPONDUE if q.echanges.filter(type=Echange.REPONSE).exists() else Question.ENVOYEE
                q.save(update_fields=["statut"])
            elif action == "regrouper":
                cible = Question.objects.filter(pk=request.POST.get("cible") or 0, statut=Question.BROUILLON).first()
                if cible and cible != q:
                    q.regroupee_dans, q.statut = cible, Question.CLOSE
                    q.save(update_fields=["regroupee_dans", "statut"])
                    return redirect(cible)
            elif action == "supprimer" and q.statut == Question.BROUILLON:
                q.delete()
                return redirect("syndic")
            return redirect(q)
        except RegleNonRespectee as e:
            erreur = str(e)
    return render(request, "syndic/question.html", {
        "q": q, "echanges": q.echanges.select_related("auteur"), "erreur": erreur,
        "peut_ecrire": services.peut_ecrire_au_syndic(request.user), "reglages_syndic": Reglages.actuels().nom_syndic,
        "autres_brouillons": Question.objects.filter(statut=Question.BROUILLON).exclude(pk=q.pk)})


@require_POST
def valider(request):
    questions = list(Question.objects.filter(pk__in=request.POST.getlist("questions")))
    try:
        decision = Decision.objects.filter(numero=request.POST.get("decision", "").strip()).first()
        if decision:
            services.valider_par_decision(questions, decision, request.user)
            messages.success(request, f"Validées par la décision {decision.numero}.")
        else:
            prop = services.soumettre_a_validation(questions, request.user)
            messages.success(request, "Les membres sont prévenus : ils ont 72 h pour donner leur avis.")
            return redirect(prop)
    except RegleNonRespectee as e:
        messages.error(request, str(e))
    return redirect("syndic")


def envoyer(request):
    pretes = list(Question.objects.filter(statut=Question.VALIDEE).select_related("dossier"))
    if request.method == "POST":
        choisies = [q for q in pretes if str(q.pk) in request.POST.getlist("questions")]
        try:
            b = services.envoyer_bordereau(choisies, request.user)
            messages.success(request, f"Envoi {b.numero} parti au syndic.")
            return redirect("syndic")
        except RegleNonRespectee as e:
            messages.error(request, str(e))
    return render(request, "syndic/envoyer.html", {
        "pretes": pretes, "apercu": services.texte_bordereau("B-…", pretes) if pretes else "",
        "peut_envoyer": services.peut_ecrire_au_syndic(request.user), "syndic": Reglages.actuels().email_syndic})


def bordereaux(request):
    return render(request, "syndic/bordereaux.html", {"bordereaux": Bordereau.objects.prefetch_related("questions")})
