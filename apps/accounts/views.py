from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_not_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.residence.emails import programmer
from apps.residence.models import Journal

from .models import JetonConnexion, Membre


def _suite(membre):
    return reverse("bienvenue") if not membre.premiere_connexion_faite else reverse("accueil")


@login_not_required
def connexion(request):
    """Étape 1 : l'adresse email. Étape 2 : regarder ses emails (ou saisir le code)."""
    if request.user.is_authenticated:
        return redirect("accueil")
    etape = "email"
    email = request.POST.get("email", "").strip().lower()
    if request.method == "POST" and request.POST.get("action") == "lien":
        membre = Membre.objects.filter(email__iexact=email, is_active=True).first()
        if membre:
            _, jeton, code = JetonConnexion.creer(membre)
            programmer(membre, "Votre lien pour entrer", "connexion",
                       {"lien": f"{settings.SITE_URL}{reverse('lien_magique', args=[jeton])}", "code": code})
            Journal.noter(membre, "lien_connexion_envoye")
        # Même réponse si l'adresse est inconnue : on ne révèle pas qui est membre.
        etape = "envoye"
    elif request.method == "POST" and request.POST.get("action") == "code":
        membre = authenticate(request, email=email, code=request.POST.get("code", ""))
        if membre:
            login(request, membre)
            Journal.noter(membre, "connexion", "code")
            return redirect(_suite(membre))
        messages.error(request, "Ce code ne marche pas. Vérifiez les 6 chiffres, ou demandez un nouveau lien.")
        etape = "envoye"
    return render(request, "accounts/connexion.html", {"etape": etape, "email": email})


@login_not_required
def lien_magique(request, jeton):
    if request.method == "POST":
        membre = authenticate(request, jeton=jeton)
        if membre:
            login(request, membre)
            Journal.noter(membre, "connexion", "lien")
            return redirect(_suite(membre))
        messages.error(request, "Ce lien n'est plus valable. Demandez-en un nouveau : c'est immédiat.")
        return redirect("connexion")
    # Les logiciels de messagerie ouvrent parfois les liens tout seuls :
    # on demande donc un appui sur « Entrer » avant de consommer le lien.
    valide = JetonConnexion.depuis_jeton(jeton) is not None
    return render(request, "accounts/lien.html", {"valide": valide})


@require_POST
def deconnexion(request):
    logout(request)
    return redirect("connexion")


def bienvenue(request):
    """Première connexion : taille du texte, puis comment être prévenu."""
    membre = request.user
    if request.method == "POST":
        for champ, choix in (("taille_texte", Membre.TAILLES), ("notif_canal", Membre.CANAUX),
                             ("notif_frequence", Membre.FREQUENCES), ("affichage", Membre.AFFICHAGES)):
            valeur = request.POST.get(champ)
            if valeur in dict(choix):
                setattr(membre, champ, valeur)
        membre.premiere_connexion_faite = True
        membre.save()
        return redirect("accueil")
    return render(request, "accounts/bienvenue.html", {"membre": membre})


def reglages(request):
    membre = request.user
    if request.method == "POST":
        modifie = False
        for champ, choix in (("taille_texte", Membre.TAILLES), ("notif_canal", Membre.CANAUX),
                             ("notif_frequence", Membre.FREQUENCES), ("affichage", Membre.AFFICHAGES)):
            valeur = request.POST.get(champ)
            if valeur in dict(choix) and getattr(membre, champ) != valeur:
                setattr(membre, champ, valeur)
                modifie = True
        if modifie:
            membre.save()
            messages.success(request, "C'est enregistré.")
        return redirect("reglages")
    return render(request, "accounts/reglages.html", {"membre": membre, "M": Membre,
                                                      "vapid": settings.VAPID_PUBLIC_KEY})


def membres(request):
    return render(request, "accounts/membres.html", {"membres": Membre.objects.filter(is_active=True)})


def menu(request):
    return render(request, "accounts/menu.html")


@login_not_required
def aide(request):
    return render(request, "accounts/aide.html")
