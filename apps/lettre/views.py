from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.assistant.client import AssistantIndisponible
from apps.votes.services import RegleNonRespectee

from . import services
from .models import Coproprietaire, Lettre


def lettres(request):
    if request.method == "POST":
        try:
            lettre = services.preparer(avant_ag=request.POST.get("avant_ag") == "1", membre=request.user)
            return redirect(lettre)
        except AssistantIndisponible as e:
            messages.error(request, str(e))
    return render(request, "lettre/lettres.html", {
        "lettres": Lettre.objects.all(), "nb_abonnes": Coproprietaire.objects.filter(desinscrit_le__isnull=True).count()})


def lettre(request, pk):
    l = get_object_or_404(Lettre, pk=pk)
    erreur = None
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "corriger":
                services.corriger(l, request.user, request.POST.get("texte", "").strip())
                messages.success(request, "Votre correction est enregistrée. L'ancienne version reste consultable.")
            elif action == "soumettre":
                services.soumettre(l, request.user)
                messages.success(request, "Les membres ont 72 h pour donner leur accord.")
            elif action == "envoyer":
                services.envoyer(l, request.user, settings.SITE_URL)
                messages.success(request, "La lettre est partie.")
            return redirect(l)
        except RegleNonRespectee as e:
            erreur = str(e)
    return render(request, "lettre/lettre.html", {"l": l, "erreur": erreur, "versions": l.versions.select_related("auteur")})


def imprimer(request, pk):
    return render(request, "lettre/imprimer.html", {"l": get_object_or_404(Lettre, pk=pk)})


def coproprietaires(request):
    if request.method == "POST":
        ajoutes = 0
        for ligne in request.POST.get("liste", "").splitlines():
            morceaux = [m.strip() for m in ligne.replace(";", ",").split(",")]
            email = next((m for m in morceaux if "@" in m), None)
            if email:
                nom = " ".join(m for m in morceaux if m and m != email)
                _, cree = Coproprietaire.objects.get_or_create(email=email.lower(), defaults={"nom": nom[:120]})
                ajoutes += cree
        messages.success(request, f"{ajoutes} adresse(s) ajoutée(s).")
        return redirect("coproprietaires")
    return render(request, "lettre/coproprietaires.html", {"liste": Coproprietaire.objects.all()})


@login_not_required
def desinscription(request, jeton):
    c = get_object_or_404(Coproprietaire, jeton=jeton)
    if request.method == "POST":
        c.desinscrit_le = timezone.now()
        c.save(update_fields=["desinscrit_le"])
    return render(request, "lettre/desinscription.html", {"c": c})
