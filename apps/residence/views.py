from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.http import JsonResponse

from apps.discussions.models import Discussion
from apps.votes.models import Decision, Proposition

from .models import Reglages


def accueil(request):
    membre = request.user
    a_faire = (Proposition.objects.filter(statut=Proposition.OUVERTE).exclude(votes__membre=membre)
               .select_related("discussion__dossier").order_by("echeance"))
    nouveautes = []
    for d in Discussion.objects.select_related("dossier")[:30]:
        n = d.non_lus_pour(membre)
        if n:
            d.nb_non_lus = n
            nouveautes.append(d)
    return render(request, "accueil.html", {
        "a_faire": a_faire, "nouveautes": nouveautes[:6],
        "dernieres_decisions": Decision.objects.all()[:3],
    })


@login_not_required
def manifest(request):
    r = Reglages.actuels()
    return JsonResponse({
        "name": r.nom_affiche,
        "short_name": r.nom_affiche[:20],
        "lang": "fr",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": "#F2F4F6",
        "theme_color": "#1F4F7A",
        "icons": [
            {"src": static("icones/icone-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": static("icones/icone-512.png"), "sizes": "512x512", "type": "image/png"},
            {"src": static("icones/icone-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
    }, json_dumps_params={"ensure_ascii": False}, content_type="application/manifest+json")


@login_not_required
def service_worker(request):
    with open(__import__("django.conf").conf.settings.BASE_DIR / "static" / "sw.js", "rb") as f:
        r = HttpResponse(f.read(), content_type="application/javascript")
    r["Service-Worker-Allowed"] = "/"
    r["Cache-Control"] = "no-cache"
    return r


@login_not_required
def hors_ligne(request):
    return render(request, "hors_ligne.html")
